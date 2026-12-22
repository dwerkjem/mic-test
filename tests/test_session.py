"""Whole-run behaviour, driven by scripted keystrokes."""

from __future__ import annotations

from conftest import CLEAN_RUN

from mictest import config, session
from mictest.devices import Mic


class TestTake:
    def test_all_mics_record_in_a_single_take(self, harness):
        assert harness.run(CLEAN_RUN) == 0
        assert len(harness.takes) == 1
        assert harness.takes[0] == [m.name for m in harness.mics]

    def test_redo_records_a_second_take(self, harness):
        assert harness.run(["", "", "r", "", "", "a", "t", "b", "n"]) == 0
        assert len(harness.takes) == 2

    def test_cue_phases_fire_in_order(self, harness):
        harness.run(CLEAN_RUN)
        assert harness.cues == ["settle", "quiet", "speak", "wrap"]

    def test_silence_cue_precedes_the_speak_cue(self, harness):
        harness.run(CLEAN_RUN)
        assert harness.output.index("SILENCE") < harness.output.index("SPEAK NOW")

    def test_noise_floor_purpose_is_explained(self, harness):
        harness.run(CLEAN_RUN)
        assert "measures the noise floor" in harness.output

    def test_read_script_is_shown(self, harness):
        harness.run(CLEAN_RUN)
        for _, line, _ in config.READ_SCRIPT:
            assert line in harness.output

    def test_failed_device_is_reported_and_excluded(self, harness):
        harness.add_broken_mic()
        assert harness.run(CLEAN_RUN) == 0
        assert "Broken Mic: simulated device failure" in harness.output
        assert "Broken Mic" not in harness.scores


class TestDropMic:
    def test_dropping_removes_it_from_the_comparison(self, harness):
        # continue -> drop #3 -> continue; two mics left means a single pair
        assert harness.run(["", "", "d", "3", "", "a", "n"]) == 0
        assert "Awful Webcam Mic" not in harness.scores
        assert set(harness.scores) == {"Good Condenser", "Middling USB Mic"}

    def test_dropped_mic_gets_no_clip(self, harness):
        harness.run(["", "", "d", "3", "", "a", "n"])
        assert len(harness.clips) == 2

    def test_dropping_does_not_re_record(self, harness):
        harness.run(["", "", "d", "3", "", "a", "n"])
        assert len(harness.takes) == 1

    def test_several_can_go_at_once(self, harness):
        harness.add_mic("Spare Mic")  # four in the take, drop the middle two
        assert harness.run(["", "", "d", "2 3", "", "a", "n"]) == 0
        assert set(harness.scores) == {"Good Condenser", "Spare Mic"}

    def test_refuses_to_leave_fewer_than_two(self, harness):
        assert harness.run(["", "", "d", "1 2", "", "a", "t", "b", "n"]) == 0
        assert "fewer than two" in harness.output
        assert len(harness.scores) == 3  # nothing was dropped

    def test_empty_input_cancels(self, harness):
        assert harness.run(["", "", "d", "", "", "a", "t", "b", "n"]) == 0
        assert len(harness.scores) == 3

    def test_out_of_range_selection_is_ignored(self, harness):
        assert harness.run(["", "", "d", "9", "", "a", "t", "b", "n"]) == 0
        assert "ignoring '9'" in harness.output
        assert len(harness.scores) == 3

    def test_levels_are_numbered_for_selection(self, harness):
        harness.run(CLEAN_RUN)
        assert "1. Good Condenser" in harness.output

    def test_drop_helper_keeps_order(self, monkeypatch):
        mics = [Mic(name=f"m{i}", description=f"Mic {i}", spec="") for i in range(4)]
        monkeypatch.setattr(session, "_read", lambda prompt: "2")
        assert [m.description for m in session.drop_mics(mics)] == [
            "Mic 0", "Mic 2", "Mic 3"]


class TestBlindness:
    def test_no_device_names_during_the_blind_phase(self, harness):
        harness.run(CLEAN_RUN)
        blind = harness.section("Blind phase", "RESULTS")
        assert not [m.description for m in harness.mics if m.description in blind]

    def test_clips_are_only_labelled_a_and_b(self, harness):
        harness.run(CLEAN_RUN)
        blind = harness.section("Blind phase", "RESULTS")
        assert "playing A" in blind and "playing B" in blind

    def test_nothing_is_played_before_the_blind_phase(self, harness):
        harness.run(CLEAN_RUN)
        assert harness.output.index("Blind phase") < harness.output.index("playing A")

    def test_three_mics_make_three_pairs(self, harness):
        harness.run(CLEAN_RUN)
        assert len(harness.plays) == 6  # two clips per pair

    def test_invalid_key_reprompts_without_voting(self, harness):
        assert harness.run(["", "", "", "a", "x", "t", "b", "n"]) == 0
        assert "Please enter one of" in harness.output


class TestResults:
    def test_scores_total_the_number_of_comparisons(self, harness):
        harness.run(CLEAN_RUN)
        assert sum(harness.scores.values()) == 3.0

    def test_a_tie_splits_the_point(self, harness):
        harness.run(CLEAN_RUN)
        assert sum(1 for v in harness.scores.values() if v % 1 == 0.5) == 2

    def test_winner_tops_the_ranking(self, harness):
        harness.run(CLEAN_RUN)
        results = harness.results
        assert results["winner"]["description"] == results["ranking"][0]["description"]

    def test_ranking_is_sorted(self, harness):
        harness.run(CLEAN_RUN)
        scores = [r["score"] for r in harness.results["ranking"]]
        assert scores == sorted(scores, reverse=True)

    def test_measured_snr_matches_the_synthetic_noise_floors(self, harness):
        harness.run(CLEAN_RUN)
        by_name = {r["description"]: r["snr_db"] for r in harness.results["ranking"]}
        assert (by_name["Good Condenser"] > by_name["Middling USB Mic"]
                > by_name["Awful Webcam Mic"])

    def test_recommendations_are_shown_and_saved(self, harness):
        harness.run(CLEAN_RUN)
        assert "RECOMMENDED SETTINGS" in harness.output
        assert all(r["recommendations"] for r in harness.results["ranking"])

    def test_narrowband_mic_is_told_about_its_ceiling(self, harness):
        harness.run(CLEAN_RUN)
        tips = next(r["recommendations"] for r in harness.results["ranking"]
                    if r["description"] == "Awful Webcam Mic")
        assert any("cannot reproduce" in t for t in tips)

    def test_clips_are_loudness_matched(self, harness):
        from mictest.capture import read_wav
        from mictest.dsp import dbfs, voiced_level
        harness.run(CLEAN_RUN)
        levels = [dbfs(voiced_level(read_wav(p))) for p in harness.dir.glob("take-*.wav")]
        assert max(levels) - min(levels) < 1.0
        assert abs(sum(levels) / len(levels) - config.TARGET_RMS_DBFS) < 1.0

    def test_one_clip_per_mic(self, harness):
        harness.run(CLEAN_RUN)
        assert len(harness.clips) == 3


class TestReplay:
    def test_replay_reuses_saved_clips(self, harness):
        harness.run(CLEAN_RUN)
        harness.plays.clear()
        harness.takes.clear()

        assert harness.run(["a", "b", "t", "n"], ["--replay"]) == 0
        assert harness.takes == []  # nothing re-recorded
        assert len(harness.plays) == 6
        assert "RECOMMENDED SETTINGS" in harness.output

    def test_replay_without_a_previous_run_explains_itself(self, harness):
        assert harness.run([], ["--replay"]) == 1
        assert "no takes.json" in harness.output


class TestCli:
    def test_guide_needs_no_devices_or_recordings(self, harness):
        assert harness.run([], ["--guide"]) == 0
        assert "POSITIONING" in harness.output

    def test_list_exits_without_recording(self, harness):
        assert harness.run([], ["--list"]) == 0
        assert "Good Condenser" in harness.output
        assert harness.takes == []

    def test_a_single_mic_is_refused(self, harness):
        harness.mics = harness.mics[:1]
        assert harness.run([""]) == 1
        assert "at least two" in harness.output
