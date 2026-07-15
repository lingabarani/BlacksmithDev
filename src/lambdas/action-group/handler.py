"""Action Group Lambda — translates Bedrock Agent NL intent to Athena SQL.

Invoked by Bedrock Agent Action Group.
Supports: queryCurrentTrends, queryTrendHistory, comparePortals, getEmergingTrends
"""
import os
import json
import time
import logging

import boto3
from aws_lambda_powertools import Logger

logger = Logger(service="action-group")
athena = boto3.client("athena", region_name="us-east-1")


def execute_athena_query(sql: str, workgroup: str, database: str) -> list[dict]:
    """Execute an Athena query and return results as list of dicts."""
    response = athena.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": database},
        WorkGroup=workgroup,
    )
    query_id = response["QueryExecutionId"]

    # Poll for completion
    max_wait = 30
    waited = 0
    while waited < max_wait:
        status = athena.get_query_execution(QueryExecutionId=query_id)
        state = status["QueryExecution"]["Status"]["State"]
        if state in ("SUCCEEDED",):
            break
        if state in ("FAILED", "CANCELLED"):
            reason = status["QueryExecution"]["Status"].get("StateChangeReason", "unknown")
            raise RuntimeError(f"Query failed: {reason}")
        time.sleep(1)
        waited += 1

    if waited >= max_wait:
        raise RuntimeError("Query timed out")

    # Get results
    results = athena.get_query_results(QueryExecutionId=query_id)
    rows = results["ResultSet"]["Rows"]
    if len(rows) < 2:
        return []

    headers = [col["VarCharValue"] for col in rows[0]["Data"]]
    records = []
    for row in rows[1:]:
        record = {}
        for i, cell in enumerate(row["Data"]):
            record[headers[i]] = cell.get("VarCharValue", "")
        records.append(record)
    return records


def build_current_trends_sql(params: dict, database: str) -> str:
    """Build SQL for current week trend query.

    Queries image_analysis_results directly for real-time results.
    """
    category = params.get("category", "")
    parameter = params.get("parameter", "predominant_color")
    garment_type = params.get("garment_type", "")

    # Map parameter names to column names
    col = parameter
    if parameter in ("color", "predominant_color"):
        col = "predominant_color"
    elif parameter in ("garment_type", "type"):
        col = "garment_type"

    sql = f"""
    SELECT {col} as attribute_value,
           COUNT(*) as count,
           ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER(), 2) as percentage
    FROM {database}.image_analysis_results
    WHERE confidence_score >= 0.5
    """
    if category:
        sql += f" AND category = '{category}'"
    if garment_type:
        sql += f" AND garment_type = '{garment_type}'"
    sql += f" GROUP BY {col} ORDER BY count DESC LIMIT 10"
    return sql


def build_trend_history_sql(params: dict, database: str) -> str:
    """Build SQL for trend evolution over time."""
    attribute = params.get("attribute", "")
    parameter = params.get("parameter", "predominant_color")
    weeks = int(params.get("weeks", "4"))

    col = "predominant_color" if parameter in ("color", "predominant_color") else parameter

    sql = f"""
    SELECT week_id, COUNT(*) as count,
           ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER(PARTITION BY week_id), 2) as percentage
    FROM {database}.image_analysis_results
    WHERE {col} = '{attribute}'
      AND confidence_score >= 0.5
    GROUP BY week_id
    ORDER BY week_id DESC
    LIMIT {weeks}
    """
    return sql


def build_compare_portals_sql(params: dict, database: str) -> str:
    """Build SQL to compare trends across portals."""
    parameter = params.get("parameter", "predominant_color")
    category = params.get("category", "")

    col = "predominant_color" if parameter in ("color", "predominant_color") else parameter

    sql = f"""
    SELECT portal_id as portal, {col} as attribute_value,
           COUNT(*) as count,
           ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER(PARTITION BY portal_id), 2) as percentage
    FROM {database}.image_analysis_results
    WHERE confidence_score >= 0.5
    """
    if category:
        sql += f" AND category = '{category}'"
    sql += f" GROUP BY portal_id, {col} ORDER BY portal_id, count DESC"
    return sql


def build_emerging_trends_sql(params: dict, database: str) -> str:
    """Build SQL for emerging/notable trends from current data."""
    parameter = params.get("parameter", "predominant_color")
    threshold = params.get("threshold", "5")

    col = "predominant_color" if parameter in ("color", "predominant_color") else parameter

    sql = f"""
    SELECT {col} as attr,
           COUNT(*) as count,
           ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER(), 2) as current_pct
    FROM {database}.image_analysis_results
    WHERE confidence_score >= 0.5
    GROUP BY {col}
    HAVING COUNT(*) >= 1
    ORDER BY count DESC LIMIT 10
    """
    return sql


def extract_params(parameters: list) -> dict:
    """Extract parameters from Bedrock Agent event format."""
    params = {}
    for param in parameters:
        name = param.get("name", "")
        value = param.get("value", "")
        if name and value:
            params[name] = value
    return params


@logger.inject_lambda_context
def lambda_handler(event: dict, context) -> dict:
    """Handle Bedrock Agent Action Group invocation."""
    function_name: str = event.get("function", "")
    parameters: list = event.get("parameters", [])

    workgroup = os.environ["ATHENA_WORKGROUP"]
    database = os.environ["GLUE_DATABASE"]

    params = extract_params(parameters)
    logger.info({"action": "action_group_invoke", "function": function_name, "params": params})

    try:
        # Build SQL based on function
        if function_name == "queryCurrentTrends":
            sql = build_current_trends_sql(params, database)
        elif function_name == "queryTrendHistory":
            sql = build_trend_history_sql(params, database)
        elif function_name == "comparePortals":
            sql = build_compare_portals_sql(params, database)
        elif function_name == "getEmergingTrends":
            sql = build_emerging_trends_sql(params, database)
        else:
            return _response(event, function_name, {"error": f"Unknown function: {function_name}"})

        # Execute query
        results = execute_athena_query(sql, workgroup, database)

        # Format response
        response_body = {
            "function": function_name,
            "results": results,
            "record_count": len(results),
            "query_parameters": params,
        }

        logger.info({"action": "query_success", "function": function_name, "records": len(results)})
        return _response(event, function_name, response_body)

    except Exception as e:
        logger.error({"action": "query_error", "function": function_name, "error": str(e)})
        return _response(event, function_name, {
            "error": str(e),
            "message": "No se pudo ejecutar la consulta. Por favor intente de nuevo.",
        })


def _response(event: dict, function_name: str, body: dict) -> dict:
    """Build Bedrock Agent response format."""
    return {
        "messageVersion": "1.0",
        "response": {
            "actionGroup": event.get("actionGroup", ""),
            "function": function_name,
            "functionResponse": {
                "responseBody": {
                    "TEXT": {"body": json.dumps(body, ensure_ascii=False)}
                }
            },
        },
    }
