"""Lambda Orchestrator — launches ECS Fargate scraping tasks.

Triggered by EventBridge Scheduler every Monday 06:00 UTC.
Reads CLUSTER_ARN, RAW_BUCKET, PORTALS from environment.
Launches one ECS Fargate task per portal.
"""
import os
import json
import logging
from datetime import datetime, timezone

import boto3
from aws_lambda_powertools import Logger

logger = Logger(service="orchestrator")
ecs = boto3.client("ecs", region_name="us-east-1")


@logger.inject_lambda_context
def lambda_handler(event: dict, context) -> dict:
    cluster_arn = os.environ["CLUSTER_ARN"]
    raw_bucket = os.environ["RAW_BUCKET"]
    portals = os.environ["PORTALS"].split(",")

    now = datetime.now(tz=timezone.utc)
    week_id = now.strftime("%Y-W%W")

    launched = []
    for portal_id in portals:
        # TODO Phase 2: look up task definition ARN per portal and call ecs.run_task
        logger.info({"action": "launch_stub", "portal": portal_id, "week_id": week_id})
        launched.append(portal_id)

    return {"statusCode": 200, "launched": launched, "week_id": week_id}
