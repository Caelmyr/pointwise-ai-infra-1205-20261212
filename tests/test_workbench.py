from tempfile import TemporaryDirectory
from threading import Thread
from http.server import ThreadingHTTPServer
import json
import unittest
from urllib.request import urlopen

from coatdrift.demo import INCIDENT, baseline_contract, sample
from coatdrift.http_api import handler_for
from coatdrift.workbench import Workbench


class TestWorkbench(unittest.TestCase):
    def test_demo_preserves_spatial_diagnosis(self):
        with Workbench(":memory:") as workbench:
            result = sample(workbench)
            classes = {
                row["batch_id"]: row["classification"]
                for row in result["diagnosis"]["batches"]
            }
            self.assertEqual(classes["B-77B"], "actuator-drift")
            self.assertEqual(classes["B-77C"], "mixed-uncertain")
            self.assertTrue(result["claim"]["accepted"])

    def test_baseline_stable_and_unstable_paths(self):
        result = baseline_contract()
        self.assertEqual(result["stable"]["action"], "release")
        self.assertEqual(result["unstable"]["action"], "hold")

    def test_all_incident_batches_receive_decisions(self):
        with Workbench(":memory:") as workbench:
            workbench.ingest(INCIDENT)
            for batch_id in ("B-77A", "B-77B", "B-77C", "B-78A"):
                workbench.decide_batch(batch_id)
            self.assertEqual(len(workbench.decisions()), 4)

    def test_decision_and_claim_survive_reopen(self):
        with TemporaryDirectory() as directory:
            path = f"{directory}/coat.db"
            with Workbench(path) as workbench:
                workbench.ingest(INCIDENT)
                decision = workbench.decide_batch("B-78A")["decision"]
                workbench.claim({
                    "decision_id": decision["decision_id"],
                    "batch_id": "B-78A",
                    "head_id": "head-a",
                    "lot_id": "lot-78",
                })
            with Workbench(path) as reopened:
                self.assertEqual(len(reopened.decisions()), 1)
                self.assertEqual(len(reopened.claims()), 1)
                self.assertTrue(reopened.audit()["valid"])

    def test_recipe_configuration_survives_reopen(self):
        with TemporaryDirectory() as directory:
            path = f"{directory}/coat.db"
            with Workbench(path) as workbench:
                workbench.configure(5, "3", "2", "2")
            with Workbench(path) as reopened:
                self.assertEqual(reopened.config.recipe_version, 5)
                self.assertEqual(reopened.config.gauge_limit, 3)

    def test_http_diagnosis_runs_from_handler_thread(self):
        workbench = Workbench(":memory:")
        workbench.ingest(INCIDENT)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(workbench))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{server.server_port}/v1/diagnosis") as response:
                payload = json.load(response)
            self.assertEqual(payload["diagnosis"]["recipe_version"], 4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=1)
            workbench.close()

