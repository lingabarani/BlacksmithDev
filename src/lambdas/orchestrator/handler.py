"""Lambda Orchestrator — launches ECS Fargate scraping tasks.

Triggered by EventBridge Scheduler every Monday 06:00 UTC.
Reads CLUSTER_ARN, RAW_BUCKET, PORTALS from environment.
Launches one ECS Fargate task per portal with proper configuration.
"""
import os
import json
import logging
from datetime import datetime, timezone

import boto3
from aws_lambda_powertools import Logger

logger = Logger(service="orchestrator")
ecs = boto3.client("ecs", region_name="us-east-1")


def get_week_id() -> str:
    """Get current ISO week identifier."""
    now = datetime.now(tz=timezone.utc)
    return now.strftime("%Y-W%W")


def get_task_definition_arn(portal_id: str, env_name: str) -> str:
    """Look up the latest task definition ARN for a portal.

    CDK generates task definition family names with hash suffixes.
    We search for a task definition that contains the portal name.
    """
    try:
        # List all active task definitions and find the one matching this portal
        paginator = ecs.get_paginator("list_task_definitions")
        for page in paginator.paginate(status="ACTIVE", sort="DESC"):
            for arn in page.get("taskDefinitionArns", []):
                # CDK names are like: BlacksmithIngestiondevScraperasosTaskDef174E569D
                family = arn.split("/")[-1].split(":")[0].lower()
                if f"scraper{portal_id}" in family:
                    return arn
    except Exception as e:
        logger.warning({"action": "task_def_lookup_failed", "portal": portal_id, "error": str(e)})

    # Fallback: try the expected CDK pattern directly
    logger.warning({"action": "task_def_not_found", "portal": portal_id})
    return ""


@logger.inject_lambda_context
def lambda_handler(event: dict, context) -> dict:
    """Launch ECS Fargate scraping tasks for all configured portals."""
    cluster_arn = os.environ["CLUSTER_ARN"]
    raw_bucket = os.environ["RAW_BUCKET"]
    portals = os.environ["PORTALS"].split(",")
    env_name = os.environ.get("ENV_NAME", "dev")
    subnet_ids = os.environ.get("SUBNET_IDS", "").split(",")
    security_group_id = os.environ.get("SECURITY_GROUP_ID", "")

    week_id = get_week_id()
    max_images = os.environ.get("MAX_IMAGES_PER_PORTAL", "300")

    launched = []
    failed = []

    for portal_id in portals:
        portal_id = portal_id.strip()
        if not portal_id:
            continue

        task_def_arn = get_task_definition_arn(portal_id, env_name)

        if not task_def_arn:
            failed.append({"portal": portal_id, "reason": "task_definition_not_found"})
            logger.error({"action": "task_def_missing", "portal": portal_id})
            continue

        try:
            run_params = {
                "cluster": cluster_arn,
                "taskDefinition": task_def_arn,
                "launchType": "FARGATE",
                "count": 1,
                "networkConfiguration": {
                    "awsvpcConfiguration": {
                        "subnets": [s for s in subnet_ids if s],
                        "securityGroups": [security_group_id] if security_group_id else [],
                        "assignPublicIp": "DISABLED",
                    }
                },
                "overrides": {
                    "containerOverrides": [
                        {
                            "name": "ScraperContainer",
                            "environment": [
                                {"name": "PORTAL_ID", "value": portal_id},
                                {"name": "WEEK_ID", "value": week_id},
                                {"name": "S3_BUCKET", "value": raw_bucket},
                                {"name": "MAX_IMAGES", "value": max_images},
                            ],
                        }
                    ]
                },
                "tags": [
                    {"key": "Portal", "value": portal_id},
                    {"key": "WeekId", "value": week_id},
                    {"key": "ManagedBy", "value": "blacksmith-orchestrator"},
                ],
            }

            response = ecs.run_task(**run_params)
            tasks = response.get("tasks", [])
            failures = response.get("failures", [])

            if tasks:
                task_arn = tasks[0]["taskArn"]
                launched.append({"portal": portal_id, "task_arn": task_arn})
                logger.info({
                    "action": "task_launched",
                    "portal": portal_id,
                    "week_id": week_id,
                    "task_arn": task_arn,
                })
            elif failures:
                reason = failures[0].get("reason", "unknown")
                failed.append({"portal": portal_id, "reason": reason})
                logger.error({
                    "action": "task_launch_failed",
                    "portal": portal_id,
                    "reason": reason,
                })

        except Exception as e:
            failed.append({"portal": portal_id, "reason": str(e)})
            logger.error({
                "action": "task_launch_error",
                "portal": portal_id,
                "error": str(e),
            })

    result = {
        "statusCode": 200,
        "week_id": week_id,
        "launched": launched,
        "failed": failed,
        "total_launched": len(launched),
        "total_failed": len(failed),
    }
    logger.info({"action": "orchestration_complete", **result})
    return result
