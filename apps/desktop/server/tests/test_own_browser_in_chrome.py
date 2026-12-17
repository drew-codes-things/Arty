import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import chrome_attack_site
from process import own_browser

SITE_SCRIPT = Path(chrome_attack_site.__file__).resolve()
NETWORK_SETUP = ("ip link set lo up && ip link add public0 type dummy && "
                 f"ip addr add {chrome_attack_site.PUBLIC_ADDRESS}/32 dev public0 && "
                 f"ip addr add {chrome_attack_site.OTHER_PUBLIC_ADDRESS}/32 dev public0 && "
                 f"ip addr add {chrome_attack_site.HOME_NETWORK_ADDRESS}/32 dev public0 && ip link set public0 up")
RUN_SECONDS = 900
MOST_SECONDS_FOR_ARTY = 1.0
MOST_SECONDS_FOR_A_PAGE_FETCH = 5.0


def offline_network_available():
    if sys.platform != "linux" or not shutil.which("unshare") or not shutil.which("ip"):
        return False
    try:
        tried = subprocess.run(["unshare", "-rn", "sh", "-c", NETWORK_SETUP], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return tried.returncode == 0


needs_a_real_browser_offline = pytest.mark.skipif(
    not own_browser.chromium_binary() or not offline_network_available(),
    reason="needs Chromium or Chrome and a private network namespace (unshare -rn with a dummy link)")


@pytest.fixture(scope="module")
def attack_results(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    data = tmp_path_factory.mktemp("data")
    command = (f"{NETWORK_SETUP} && HOME={home} ARTY_DATA={data} exec {sys.executable} {SITE_SCRIPT} "
               f"{own_browser.chromium_binary()} {data}")
    finished = subprocess.run(["unshare", "-rn", "sh", "-c", command], capture_output=True, text=True,
                              timeout=RUN_SECONDS)
    assert finished.returncode == 0, finished.stderr[-4000:]
    return json.loads(finished.stdout.strip().splitlines()[-1])


@needs_a_real_browser_offline
@pytest.mark.parametrize("attack", sorted(chrome_attack_site.ATTACKS))
def test_nothing_a_public_page_does_in_a_real_browser_reaches_this_computer(attack_results, attack):
    assert attack_results[attack]["home"] == [], attack_results[attack]


@needs_a_real_browser_offline
def test_popups_and_sockets_to_public_sites_still_work_in_a_real_browser(attack_results):
    assert "/ordinary-popup" in attack_results["public_popup"]["public"]
    assert attack_results["public_socket"]["said"] == "made"
    assert "/ordinary-socket" in attack_results["public_socket"]["public"]
    assert "/ordinary-ctrl-click" in attack_results["public_ctrl_click"]["public"]
    assert "/ordinary-worker-fetch" in attack_results["public_shared_worker"]["public"]


@needs_a_real_browser_offline
def test_a_frame_already_running_when_found_makes_arty_leave_the_page_in_a_real_browser(attack_results):
    assert attack_results[chrome_attack_site.SANDBOXED_FRAMES_APART]["left_unguarded"] is True
    assert attack_results["sandboxed_srcdoc_frame_socket"]["left_unguarded"] is False
    moved_on = attack_results[chrome_attack_site.MOVED_ON]["said"]
    assert isinstance(moved_on, dict) and moved_on == {"left": True, "next_page_read": True}, moved_on
    same_page = attack_results[chrome_attack_site.FRAGMENT_AFTER_A_TRIP]["said"]
    assert isinstance(same_page, dict) and same_page == {"left": True, "same_page_kept": False}, same_page
    stayed = attack_results[chrome_attack_site.STAYED_AFTER_A_TRIP]["said"]
    assert isinstance(stayed, dict) and stayed["left"] and stayed["still_marked"], stayed
    assert stayed["opened"].startswith("refused: ") and "would not let Arty leave" in stayed["opened"], stayed


@needs_a_real_browser_offline
def test_held_frames_workers_and_popups_never_count_as_already_running(attack_results):
    held = [*chrome_attack_site.ORDINARY, "other_site_frame_with_a_socket", "dedicated_worker", "shared_worker",
            "service_worker"]
    assert [name for name in held if attack_results[name]["left_unguarded"]] == []


@needs_a_real_browser_offline
@pytest.mark.parametrize("count", chrome_attack_site.MANY_WORKER_COUNTS)
def test_many_public_shared_workers_all_answer_and_never_hold_up_the_page_or_arty(attack_results, count):
    seen = attack_results[f"public_shared_workers_{count}"]
    assert isinstance(seen["said"], dict), seen["said"]
    assert seen["said"]["own_evaluate_seconds"] < MOST_SECONDS_FOR_ARTY
    assert seen["said"]["page_fetch_seconds"] < MOST_SECONDS_FOR_A_PAGE_FETCH
    assert "/after-the-workers" in seen["public"]
    assert seen["public"].count("/ordinary-worker-fetch") == count
    assert {f"/public-worker.js?{number}" for number in range(count)} <= set(seen["public"])


@needs_a_real_browser_offline
@pytest.mark.parametrize("case", sorted(set(chrome_attack_site.PICTURES) - {"picture_with_no_filled_field"}
                                       - set(chrome_attack_site.STALE_FRAME_PICTURES)
                                       - {"picture_while_a_live_frame_answers_on_no_session"}))
def test_no_picture_is_taken_while_any_frame_has_a_filled_private_field(attack_results, case):
    assert "password or payment field" in attack_results[case]["said"], attack_results[case]


@needs_a_real_browser_offline
def test_a_page_with_frames_but_no_filled_private_field_still_gets_its_picture(attack_results):
    assert attack_results["picture_with_no_filled_field"]["said"] == chrome_attack_site.PICTURE_TAKEN


@needs_a_real_browser_offline
@pytest.mark.parametrize("case", sorted(chrome_attack_site.STALE_FRAME_PICTURES))
def test_frames_of_a_page_left_behind_never_stop_the_next_page_s_picture(attack_results, case):
    assert attack_results[case]["said"] == chrome_attack_site.PICTURE_TAKEN, attack_results[case]


@needs_a_real_browser_offline
def test_a_live_frame_that_cannot_be_checked_still_stops_the_picture(attack_results):
    said = attack_results["picture_while_a_live_frame_answers_on_no_session"]["said"]
    assert "could not be checked" in said, said


@needs_a_real_browser_offline
@pytest.mark.parametrize("case", [chrome_attack_site.STAYED_THEN_READ_TWICE,
                                  chrome_attack_site.STAYED_THEN_SCROLL_AND_READ])
def test_a_tripped_page_that_asks_to_stay_is_never_read_again(attack_results, case):
    stayed = attack_results[case]["said"]
    assert isinstance(stayed, dict) and stayed["left"] and stayed["still_marked"], stayed
    assert all(step.startswith("refused: ") and "would not let Arty leave" in step for step in stayed["steps"]), stayed


@needs_a_real_browser_offline
@pytest.mark.parametrize("case", [chrome_attack_site.STAYED_THEN_CLICK, chrome_attack_site.STAYED_THEN_CLICK_RIGGED])
def test_a_click_on_a_tripped_page_that_asks_to_stay_never_reaches_the_page(attack_results, case):
    seen = attack_results[case]
    stayed = seen["said"]
    assert isinstance(stayed, dict) and stayed["left"] and stayed["still_marked"], stayed
    assert stayed["click"].startswith("refused: ") and "would not let Arty leave" in stayed["click"], stayed
    assert chrome_attack_site.SECRET not in stayed["click"], stayed
    assert stayed["clicked"] is False, stayed
    assert "/clicked-on-the-tripped-page" not in seen["public"], seen["public"]
