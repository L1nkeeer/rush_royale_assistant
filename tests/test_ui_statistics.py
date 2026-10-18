from types import SimpleNamespace

from ui.main_window import MainWindow


class _Label:
    def __init__(self):
        self.value = None

    def setText(self, value):
        self.value = value


def _window_for_stats(recording, live=None):
    window = MainWindow.__new__(MainWindow)
    window.recorder = SimpleNamespace(
        is_running=recording,
        get_live_match_stats=lambda: live or {},
    )
    window.db = SimpleNamespace(get_observation_statistics=lambda: {
        "actions_recorded": 214, "merges": 97, "upgrades": 6,
        "abilities": 2, "ai_player_agreement": 80.0,
    })
    for name in (
        "lbl_obs_merges", "lbl_obs_upgrades", "lbl_m_actions",
        "lbl_m_merges", "lbl_m_upgrades", "lbl_m_abilities", "lbl_m_agreement",
    ):
        setattr(window, name, _Label())
    return window


def test_idle_dashboard_does_not_show_old_database_actions():
    window = _window_for_stats(False)
    window._refresh_observation_statistics()
    assert window.lbl_obs_merges.value == "0"
    assert window.lbl_m_upgrades.value == "0"
    assert window.lbl_m_actions.value == "0"


def test_active_dashboard_uses_current_recording_counters():
    window = _window_for_stats(True, {"actions": 3, "merges": 1, "upgrades": 2, "abilities": 0})
    window._refresh_observation_statistics()
    assert window.lbl_m_actions.value == "3"
    assert window.lbl_obs_merges.value == "1"
    assert window.lbl_m_upgrades.value == "2"
