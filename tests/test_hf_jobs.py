#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "bin" / "hf-jobs"


def load_cli_module():
    loader = importlib.machinery.SourceFileLoader("hf_jobs_cli", str(CLI_PATH))
    spec = importlib.util.spec_from_loader("hf_jobs_cli", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class MockState:
    def __init__(self):
        self.requests = []
        self.inspect_calls = 0
        self.job_stage = "RUNNING"


def make_handler(state: MockState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, status, body, headers=None, content_type="application/json"):
            if isinstance(body, (dict, list)):
                raw = json.dumps(body).encode()
            elif isinstance(body, str):
                raw = body.encode()
            else:
                raw = body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(raw)

        def _path(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            prefix = "/v1/gateway/custom_api/conn123"
            if path.startswith(prefix):
                path = path[len(prefix):]
            return path, urllib.parse.parse_qs(parsed.query)

        def _record(self, method):
            state.requests.append({
                "method": method,
                "path": self.path,
                "auth": self.headers.get("Authorization"),
            })

        def do_GET(self):
            self._record("GET")
            path, query = self._path()
            if path == "/api/whoami-v2":
                return self._send(200, {"name": "testuser", "type": "user"})
            if path == "/api/jobs/hardware":
                return self._send(200, [{
                    "name": "cpu-basic", "cpu": "2 vCPU", "ram": "16 GB",
                    "accelerator": None, "unitCostUSD": 0.000167, "availability": "available",
                }])
            if path == "/api/jobs/testuser":
                jobs = [{
                    "id": "job1", "createdAt": "2026-01-01T00:00:00Z",
                    "dockerImage": "python:3.12", "command": ["python", "-c", "print(1)"],
                    "labels": {"name": "test-job"}, "status": {"stage": "RUNNING"},
                    "durations": {"runningSecs": 65},
                }]
                if "page" in query:
                    jobs = []
                return self._send(200, jobs)
            if path == "/api/jobs/testuser/job1":
                state.inspect_calls += 1
                if state.job_stage == "COMPLETED_AFTER_TWO" and state.inspect_calls >= 2:
                    stage = "COMPLETED"
                else:
                    stage = state.job_stage
                return self._send(200, {
                    "id": "job1", "owner": {"name": "testuser"},
                    "status": {"stage": stage}, "labels": {"name": "test-job"},
                    "command": ["python", "-c", "print(1)"], "flavor": "cpu-basic",
                })
            if path == "/api/jobs/testuser/job1/logs":
                events = (
                    'data: {"data": "===== Job started =====\\n", "timestamp": "t"}\n\n'
                    'data: {"data": "hello\\n", "timestamp": "t"}\n\n'
                )
                return self._send(200, events, content_type="text/event-stream")
            if path == "/api/jobs/testuser/job1/metrics":
                event = json.dumps({
                    "cpu_usage_pct": 12, "cpu_millicores": 2000,
                    "memory_used_bytes": 1024, "memory_total_bytes": 2048,
                    "rx_bps": 0, "tx_bps": 0, "gpus": {},
                })
                return self._send(200, f"data: {event}\n\n", content_type="text/event-stream")
            if path == "/api/scheduled-jobs/testuser":
                return self._send(200, [{
                    "id": "sched1", "schedule": "@daily", "suspend": False,
                    "concurrency": False, "jobSpec": {"command": ["python", "-c", "print(1)"]},
                }])
            if path == "/api/scheduled-jobs/testuser/sched1":
                return self._send(200, {
                    "id": "sched1", "schedule": "@daily", "suspend": False,
                    "owner": {"name": "testuser"},
                })
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            self._record("POST")
            path, _query = self._path()
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode() or "{}") if length else {}
            if path == "/api/jobs/testuser":
                if (body.get("labels") or {}).get("billing_error") == "1":
                    return self._send(402, {"error": "Pre-paid credit balance is insufficient"})
                return self._send(201, {
                    "id": "newjob", "owner": {"name": "testuser"},
                    "status": {"stage": "SCHEDULING"}, "labels": body.get("labels"),
                    "flavor": body.get("flavor"),
                })
            if path == "/api/jobs/testuser/job1/cancel":
                return self._send(200, {"ok": True})
            if path == "/api/scheduled-jobs/testuser":
                return self._send(201, {
                    "id": "sched-new", "schedule": body.get("schedule"),
                    "jobSpec": body.get("jobSpec"),
                })
            if path in (
                "/api/scheduled-jobs/testuser/sched1/suspend",
                "/api/scheduled-jobs/testuser/sched1/resume",
            ):
                return self._send(200, {})
            if path == "/api/scheduled-jobs/testuser/sched1/run":
                return self._send(200, {"id": "triggered-job"})
            return self._send(404, {"error": "not found"})

        def do_PUT(self):
            self._record("PUT")
            path, _query = self._path()
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode() or "{}") if length else {}
            if path == "/api/jobs/testuser/job1/labels":
                return self._send(200, {"id": "job1", "labels": body.get("labels")})
            if path == "/api/scheduled-jobs/testuser/sched1/labels":
                return self._send(200, {"id": "sched1", "labels": body.get("labels")})
            return self._send(404, {"error": "not found"})

        def do_DELETE(self):
            self._record("DELETE")
            path, _query = self._path()
            if path == "/api/scheduled-jobs/testuser/sched1":
                return self._send(200, {})
            return self._send(404, {"error": "not found"})

    return Handler


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = MockState()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.state))
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.gateway = f"http://127.0.0.1:{cls.port}/v1/gateway/custom_api/conn123"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.state.requests.clear()
        self.state.inspect_calls = 0
        self.state.job_stage = "RUNNING"

    def run_cli(self, *args, expect=0):
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("HF_JOBS_"):
                env.pop(key)
        cmd = [sys.executable, str(CLI_PATH), "--gateway", self.gateway, *args]
        proc = subprocess.run(cmd, text=True, capture_output=True, env=env, timeout=30)
        if proc.returncode != expect:
            self.fail(
                f"expected exit {expect}, got {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
            )
        return proc

    def test_discovery_from_gateway_list(self):
        module = load_cli_module()
        module.GATEWAY_LIST_URLS = (f"http://127.0.0.1:{self.port}/v1/gateway/list",)
        # Temporary handler for the list endpoint: reuse the same server by
        # checking the path in a small wrapper is not necessary; build a fresh server.
        class ListHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                body = json.dumps({
                    "connections": [{
                        "id": "conn123", "provider": "custom_api",
                        "provider_account_id": "huggingface-jobs",
                        "provider_account_name": "huggingface-jobs",
                        "display_name": "huggingface-jobs",
                        "gateway_base_url": f"http://127.0.0.1:{self.server.server_address[1]}/v1/gateway/custom_api/conn123",
                        "provider_info": {"base_api_url": "https://huggingface.co",
                                          "description": "Hugging Face Jobs API"},
                    }],
                    "restricted": [],
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), ListHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            module.GATEWAY_LIST_URLS = (f"http://127.0.0.1:{server.server_address[1]}/v1/gateway/list",)
            found = module.discover_gateway(None)
            self.assertTrue(found.endswith("/v1/gateway/custom_api/conn123"))
        finally:
            server.shutdown()
            server.server_close()

    def test_doctor_json(self):
        proc = self.run_cli("--json", "doctor")
        data = json.loads(proc.stdout)
        self.assertEqual(data["namespace"], "testuser")
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["hardware_count"], 1)
        for req in self.state.requests:
            self.assertIsNone(req["auth"], "Sprite must not send Authorization header")

    def test_hardware_table(self):
        proc = self.run_cli("hardware")
        self.assertIn("cpu-basic", proc.stdout)
        self.assertIn("$0.000167/min", proc.stdout)

    def test_run_builds_job_spec(self):
        proc = self.run_cli(
            "run", "--flavor", "cpu-basic", "--timeout", "5m", "--name", "smoke",
            "--env", "FOO=bar", "--label", "team=ml", "--expose", "8000", "--ssh",
            "--volume", "dataset:org/data:/data:ro",
            "python:3.12", "python", "-c", "print('hello')",
        )
        self.assertIn("Job started: testuser/newjob", proc.stdout)
        post = next(r for r in self.state.requests if r["method"] == "POST")
        self.assertEqual(post["path"], "/v1/gateway/custom_api/conn123/api/jobs/testuser")

    def test_run_spec_body_and_402_error(self):
        # Use a tiny capture server to inspect the request body exactly.
        captured = {}

        class CaptureHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                captured["body"] = json.loads(self.rfile.read(length).decode())
                body = json.dumps({"id": "newjob", "owner": {"name": "testuser"}}).encode()
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), CaptureHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            gw = f"http://127.0.0.1:{server.server_address[1]}"
            env = os.environ.copy()
            cmd = [
                sys.executable, str(CLI_PATH), "--gateway", gw, "--namespace", "testuser",
                "run", "--flavor", "cpu-basic", "--timeout", "5m", "--name", "smoke",
                "--env", "FOO=bar", "--label", "team=ml", "--secret", "A=B",
                "--expose", "8000", "--ssh", "--volume", "dataset:org/data:/data:ro",
                "python:3.12", "python", "-c", "print('hello')",
            ]
            proc = subprocess.run(cmd, text=True, capture_output=True, env=env, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(captured["body"], {
            "command": ["python", "-c", "print('hello')"],
            "arguments": [],
            "environment": {"FOO": "bar"},
            "flavor": "cpu-basic",
            "secrets": {"A": "B"},
            "timeoutSeconds": 300,
            "labels": {"team": "ml", "name": "smoke"},
            "volumes": [{"type": "dataset", "source": "org/data", "mountPath": "/data", "readOnly": True}],
            "expose": {"ports": [8000]},
            "ssh": {"enabled": True},
            "dockerImage": "python:3.12",
        })

        proc = self.run_cli(
            "run", "--label", "billing_error=1", "python:3.12", "true",
            expect=2,
        )
        self.assertIn("HTTP 402", proc.stderr)
        self.assertIn("insufficient", proc.stderr)

    def test_ps_and_limits(self):
        proc = self.run_cli("--json", "ps", "--all")
        jobs = json.loads(proc.stdout)
        self.assertEqual(jobs[0]["id"], "job1")
        proc = self.run_cli("ps")
        self.assertIn("test-job", proc.stdout)
        self.assertIn("RUNNING", proc.stdout)

    def test_inspect_logs_stats_cancel_labels(self):
        proc = self.run_cli("inspect", "job1")
        self.assertIn("Stage:      RUNNING", proc.stdout)

        proc = self.run_cli("logs", "job1")
        self.assertEqual(proc.stdout.strip(), "hello")

        proc = self.run_cli("--json", "stats", "job1")
        stats = json.loads(proc.stdout)
        self.assertEqual(stats[0]["metrics"]["cpu_usage_pct"], 12)

        proc = self.run_cli("cancel", "testuser/job1")
        self.assertIn("Cancelled job testuser/job1", proc.stdout)

        proc = self.run_cli("labels", "job1", "--name", "renamed")
        self.assertIn("renamed", proc.stdout)
        put = next(r for r in self.state.requests if r["method"] == "PUT")
        self.assertEqual(put["path"], "/v1/gateway/custom_api/conn123/api/jobs/testuser/job1/labels")

    def test_wait(self):
        self.state.job_stage = "COMPLETED"
        proc = self.run_cli("wait", "--poll-interval", "0.01", "job1")
        self.assertIn("job1 COMPLETED", proc.stdout)
        self.state.job_stage = "ERROR"
        proc = self.run_cli("wait", "--poll-interval", "0.01", "job1", expect=1)
        self.assertIn("job1 ERROR", proc.stdout)

    def test_scheduled_commands(self):
        proc = self.run_cli(
            "scheduled", "create", "--schedule", "@daily", "--flavor", "cpu-basic",
            "python:3.12", "python", "-c", "print(1)",
        )
        self.assertIn("Scheduled job created", proc.stdout)
        proc = self.run_cli("scheduled", "ls")
        self.assertIn("sched1", proc.stdout)
        proc = self.run_cli("scheduled", "run", "sched1")
        self.assertIn("triggered-job", proc.stdout)
        proc = self.run_cli("scheduled", "delete", "sched1")
        self.assertIn("Deleted scheduled job sched1", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
