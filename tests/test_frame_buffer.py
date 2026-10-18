"""
Unit tests for FastFrameBuffer:
- Zero backlog guarantees
- Atomic frame updates
- Non-blocking latest-frame preview repeating
- Dropped frames accounting
"""

import time
import numpy as np
import pytest

from vision.frame_buffer import FastFrameBuffer


def test_frame_buffer_put_and_preview():
    buf = FastFrameBuffer()
    assert buf.get_latest_preview_frame() == (None, 0, 0.0)

    frame1 = np.zeros((100, 100, 3), dtype=np.uint8)
    frame1[0, 0, 0] = 42
    id1 = buf.put_frame(frame1)
    assert id1 == 1

    # Preview retrieves latest frame
    f, fid, ts = buf.get_latest_preview_frame()
    assert fid == 1
    assert f is not None
    assert f[0, 0, 0] == 42

    # Smooth repeat: preview can be called repeatedly without losing the frame
    f_again, fid_again, _ = buf.get_latest_preview_frame()
    assert fid_again == 1
    assert f_again is not None

    # Put a newer frame
    frame2 = np.ones((100, 100, 3), dtype=np.uint8) * 100
    id2 = buf.put_frame(frame2)
    assert id2 == 2

    f2, fid2, _ = buf.get_latest_preview_frame()
    assert fid2 == 2
    assert f2[0, 0, 0] == 100


def test_frame_buffer_zero_backlog_and_dropping():
    buf = FastFrameBuffer()

    # Capture 10 frames rapidly without vision consuming
    for i in range(10):
        frame = np.full((50, 50, 3), i, dtype=np.uint8)
        buf.put_frame(frame)

    assert buf.total_captured == 10
    # Backlog must remain <= 1
    assert buf.current_backlog <= 1

    # Vision consumes only the latest frame (frame 10)
    vf, v_id, _ = buf.get_latest_vision_frame(last_processed_id=0, timeout=0.01)
    assert v_id == 10
    assert vf is not None
    assert vf[0, 0, 0] == 9

    # Vision tries again with same id -> returns None (no new frame)
    vf_none, same_id, _ = buf.get_latest_vision_frame(last_processed_id=10, timeout=0.01)
    assert vf_none is None
    assert same_id == 10

    # Put frame 11 and 12
    buf.put_frame(np.zeros((50, 50, 3), dtype=np.uint8))
    buf.put_frame(np.zeros((50, 50, 3), dtype=np.uint8))

    assert buf.total_dropped >= 9  # earlier dropped frames accounted
