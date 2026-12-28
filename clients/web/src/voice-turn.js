/**
 * Deterministic voice turn-taking primitives for the live call UI.
 * No browser APIs: timing and VAD policy can be tested without a microphone.
 */
export const VOICE_TURN_TIMING = Object.freeze({
  normalStartFrames: 3,
  playbackStartFrames: 24,
  endpointSilenceMs: 1800,
  maximumUtteranceMs: 45000,
  playbackNoiseFloorMultiplier: 3.8,
  normalNoiseFloorMultiplier: 2.0,
  playbackMinimumRms: 0.008,
  normalMinimumRms: 0.0018,
  interruptionPrerollChunks: 2,
});

export function voiceDetectionThreshold(noiseFloor, duringPlayback = false) {
  const floor = Number.isFinite(Number(noiseFloor)) ? Math.max(0, Number(noiseFloor)) : 0;
  return duringPlayback
    ? Math.max(VOICE_TURN_TIMING.playbackMinimumRms, floor * VOICE_TURN_TIMING.playbackNoiseFloorMultiplier)
    : Math.max(VOICE_TURN_TIMING.normalMinimumRms, floor * VOICE_TURN_TIMING.normalNoiseFloorMultiplier);
}

export function voiceStartFrameThreshold(duringPlayback = false) {
  return duringPlayback ? VOICE_TURN_TIMING.playbackStartFrames : VOICE_TURN_TIMING.normalStartFrames;
}

export function shouldEndVoiceTurn(now, lastVoiceAt, speechStartedAt) {
  if (![now, lastVoiceAt, speechStartedAt].every(Number.isFinite)) return false;
  return now - lastVoiceAt >= VOICE_TURN_TIMING.endpointSilenceMs
    || now - speechStartedAt >= VOICE_TURN_TIMING.maximumUtteranceMs;
}

export function retainRecentAudioChunks(chunks, limit = VOICE_TURN_TIMING.interruptionPrerollChunks) {
  if (!Array.isArray(chunks) || !Number.isInteger(limit) || limit < 0) return [];
  return limit === 0 ? [] : chunks.slice(-limit);
}
