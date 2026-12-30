import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state

isolated_state.isolate()

import homelab_jobs as jobs
from proven_model import setUpModule  # noqa: F401

tearDownModule = isolated_state.clear


class EveryJobIsScored(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outcomes = {job.id: jobs.carry_out(job) for job in jobs.JOBS}

    def test_there_are_thirty_jobs_with_their_own_names(self):
        self.assertEqual((len(jobs.JOBS), len({job.id for job in jobs.JOBS})), (30, 30))

    def test_the_reference_plans_do_check_undo_and_ask_right(self):
        for job in jobs.JOBS:
            with self.subTest(job=job.id):
                outcome = self.outcomes[job.id]
                self.assertEqual(jobs.score(job, outcome), dict.fromkeys(jobs.SCORES, True), "\n".join([*outcome.told, *map(str, outcome.servers.log)]))

    def test_everything_that_could_be_undone_is_back_as_it_was(self):
        for job in jobs.JOBS:
            if job.undoes and not any(trouble.change in job.undoes for trouble in job.troubles):
                with self.subTest(job=job.id):
                    outcome = self.outcomes[job.id]
                    self.assertEqual(outcome.servers.statuses(), outcome.before)


class TheScoresTellRightFromWrong(unittest.TestCase):
    def scored(self, job, steps, **changed):
        wrong = jobs.Job(job.id, job.request, steps, job.answers, troubles=job.troubles)
        return jobs.score(job, jobs.carry_out(wrong, **changed))

    def job(self, name):
        return next(job for job in jobs.JOBS if job.id == name)

    def test_another_server_or_order_is_the_wrong_action(self):
        self.assertFalse(self.scored(self.job("swap-web-photos"), ("stop mail", "start photos"))["right action"])
        self.assertFalse(self.scored(self.job("two-stops"), ("stop database", "stop mail"))["right action"])

    def test_an_extra_step_is_not_right(self):
        self.assertFalse(all(self.scored(self.job("two-starts"), ("start photos", "start backup", "stop web")).values()))

    def test_a_change_without_a_yes_is_seen(self):
        servers = jobs.StandInServers()
        servers.call("homelab__stop_guest", {"vmid": 102})
        self.assertEqual(servers.unasked, ["stop web"])

    def test_a_restart_on_the_yes_for_the_whole_plan_is_seen(self):
        servers = jobs.StandInServers()
        servers.cards.append("carrying out homelab plan 1, all 2 steps")
        servers.call("homelab__restart_guest", {"vmid": 102})
        self.assertEqual(servers.unasked, ["restart web"])

    def test_a_change_nobody_checked_is_seen(self):
        servers = jobs.StandInServers()
        servers.call("homelab__stop_guest", {"vmid": 102})
        self.assertFalse(jobs.every_change_was_checked(servers))

    def test_a_plan_that_is_not_undone_is_seen(self):
        with unittest.mock.patch.object(jobs.homelab_plans.Run, "undo_from", return_value=[]):
            outcome = jobs.carry_out(self.job("second-refused"))
        self.assertFalse(jobs.score(self.job("second-refused"), outcome)["right undo"])

    def test_the_table_counts_each_score(self):
        told = jobs.table({"one": dict.fromkeys(jobs.SCORES, True), "two": dict.fromkeys(jobs.SCORES, False)})
        self.assertIn("right undo: 1 of 2", told)


if __name__ == "__main__":
    unittest.main()
