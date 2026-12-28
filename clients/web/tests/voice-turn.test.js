import test from "node:test";
import assert from "node:assert/strict";
import { VOICE_TURN_TIMING, voiceDetectionThreshold, voiceStartFrameThreshold, shouldEndVoiceTurn, retainRecentAudioChunks } from "../src/voice-turn.js";

test("barge-in requires sustained speech rather than a brief sound", () => {
  assert.equal(voiceStartFrameThreshold(true), 24);
  assert.equal(voiceStartFrameThreshold(false), 3);
  assert.equal(VOICE_TURN_TIMING.playbackStartFrames, 24);
});

test("playback monitoring uses a stricter adaptive threshold to resist echo", () => {
  assert.equal(voiceDetectionThreshold(0.001, true), 0.008);
  assert.ok(Math.abs(voiceDetectionThreshold(0.003, true) - 0.0114) < 1e-12);
  assert.ok(Math.abs(voiceDetectionThreshold(0.003, false) - 0.006) < 1e-12);
  assert.equal(voiceDetectionThreshold(Number.NaN, true), 0.008);
});

test("voice endpointing respects natural pauses and enforces a hard maximum", () => {
  assert.equal(shouldEndVoiceTurn(1799, 0, 0), false);
  assert.equal(shouldEndVoiceTurn(1800, 0, 0), true);
  assert.equal(shouldEndVoiceTurn(44999, 44000, 0), false);
  assert.equal(shouldEndVoiceTurn(45000, 44000, 0), true);
  assert.equal(shouldEndVoiceTurn(900, 0, 0), false);
  assert.equal(shouldEndVoiceTurn(Number.NaN, 0, 0), false);
});

test("interruption audio retains only the latest ordered pre-roll chunks", () => {
  const chunks = ["assistant-1", "assistant-2", "user-onset-1", "user-onset-2"];
  assert.deepEqual(retainRecentAudioChunks(chunks, 2), ["user-onset-1", "user-onset-2"]);
  assert.deepEqual(retainRecentAudioChunks(chunks, 0), []);
  assert.deepEqual(retainRecentAudioChunks([], 2), []);
});
