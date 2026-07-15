"""Local API server for Blacksmith Fashion Trends frontend.

Bridges the browser frontend to the AWS Lambda Action Group.
Queries live data from Athena via the deployed Lambda function.

Usage: python server.py
Then open http://localhost:8080 in your browser.
"""
import json
import base64
import os
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

import boto3

REGION = "us-east-1"
PROFILE = "blacksmith"
LAMBDA_FUNCTION = "Blacksmith-Conversational-ActionGroupLambdaFunctio-8EfbeIhYp03x"

# Use the blacksmith profile
session = boto3.Session(profile_name=PROFILE, region_name=REGION)
lambda_client = session.client("lambda")


def invoke_action_group(function_name: str, parameters: list) -> dict:
    """Invoke the Action Group Lambda with the given function and params."""
    payload = {
        "function": function_name,
        "parameters": parameters,
        "actionGroup": "TrendQueryActionGroup",
    }
    response = lambda_client.invoke(
        FunctionName=LAMBDA_FUNCTION,
        Payload=json.dumps(payload).encode(),
    )
    result = json.loads(response["Payload"].read())
    # Parse the nested response
    body = result.get("response", {}).get("functionResponse", {}).get("responseBody", {}).get("TEXT", {}).get("body", "{}")
    return json.loads(body)


class BlacksmithHandler(SimpleHTTPRequestHandler):
    """Handles both static file serving and API requests."""

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/api/query":
            self.handle_query(parse_qs(parsed.query))
        elif parsed.path == "/" or parsed.path == "/index.html":
            self.path = "/index.html"
            super().do_GET()
        else:
            super().do_GET()

    def do_POST(self):
        if self.path == "/api/query":
            content_length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(content_length))
            self.handle_post_query(body)
        else:
            self.send_error(404)

    def handle_post_query(self, body):
        """Handle POST /api/query — routes user question to the right Lambda function."""
        question = body.get("question", "").lower()

        try:
            # Route question to appropriate Action Group function
            if any(w in question for w in ["color", "colour", "negro", "azul", "verde", "blanco", "rosa", "rojo"]):
                result = invoke_action_group("queryCurrentTrends", [
                    {"name": "parameter", "value": "predominant_color"},
                ])
            elif any(w in question for w in ["pattern", "liso", "rayas", "floral", "camuflaje", "animal"]):
                result = invoke_action_group("queryCurrentTrends", [
                    {"name": "parameter", "value": "pattern"},
                ])
            elif any(w in question for w in ["design", "sleeve", "neckline", "silhouette", "manga", "cuello", "detail"]):
                result = invoke_action_group("queryCurrentTrends", [
                    {"name": "parameter", "value": "design"},
                ])
            elif any(w in question for w in ["garment", "type", "prenda", "chaqueta", "blazer", "jacket"]):
                result = invoke_action_group("queryCurrentTrends", [
                    {"name": "parameter", "value": "garment_type"},
                ])
            elif any(w in question for w in ["history", "changed", "evolution", "weeks", "trend over"]):
                # Extract attribute from question
                attr = "Negro"  # default
                for a in ["Negro", "Azul", "Verde", "Liso", "Floral", "Animal print"]:
                    if a.lower() in question:
                        attr = a
                        break
                result = invoke_action_group("queryTrendHistory", [
                    {"name": "parameter", "value": "predominant_color"},
                    {"name": "attribute", "value": attr},
                    {"name": "weeks", "value": "4"},
                ])
            elif any(w in question for w in ["compare", "portal", "cross-portal", "versus"]):
                result = invoke_action_group("comparePortals", [
                    {"name": "parameter", "value": "predominant_color"},
                ])
            elif any(w in question for w in ["emerging", "new trend", "rising"]):
                result = invoke_action_group("getEmergingTrends", [
                    {"name": "parameter", "value": "predominant_color"},
                    {"name": "threshold", "value": "5"},
                ])
            else:
                # Default: query colors
                result = invoke_action_group("queryCurrentTrends", [
                    {"name": "parameter", "value": "predominant_color"},
                ])

            self.send_json(200, {"status": "ok", "data": result, "source": "live_athena"})

        except Exception as e:
            self.send_json(500, {"status": "error", "message": str(e)})

    def handle_query(self, params):
        """Handle GET /api/query?fn=...&params=..."""
        fn = params.get("fn", ["queryCurrentTrends"])[0]
        param_str = params.get("params", ["[]"])[0]
        try:
            parameters = json.loads(param_str)
            result = invoke_action_group(fn, parameters)
            self.send_json(200, {"status": "ok", "data": result, "source": "live_athena"})
        except Exception as e:
            self.send_json(500, {"status": "error", "message": str(e)})

    def send_json(self, code, data):
        """Send a JSON response."""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()


if __name__ == "__main__":
    port = 8080
    server = HTTPServer(("localhost", port), BlacksmithHandler)
    print(f"\n  Blacksmith Fashion Trends — Local Server")
    print(f"  =========================================")
    print(f"  Open: http://localhost:{port}")
    print(f"  AWS Profile: {PROFILE}")
    print(f"  Lambda: {LAMBDA_FUNCTION}")
    print(f"  Region: {REGION}")
    print(f"  Press Ctrl+C to stop\n")
    server.serve_forever()
