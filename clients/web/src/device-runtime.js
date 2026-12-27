/**
 * SovereignOS device boundary.
 *
 * The web/Capacitor client may discover native capability providers, but this
 * module never requests permissions. Native plugins must be explicitly
 * registered by the host application and permission state must be supplied by
 * the invoking feature after a user action.
 */
export const DEVICE_CAPABILITIES = Object.freeze([
  "device.identity",
  "device.secure-storage",
  "device.biometrics",
  "device.notifications",
  "device.share",
  "device.health",
  "device.inference",
]);

export function detectDeviceRuntime(capacitor = globalThis.Capacitor) {
  let platform = "web";
  let isNative = false;
  try {
    if (typeof capacitor?.getPlatform === "function") {
      platform = String(capacitor.getPlatform() || "web").toLowerCase();
    }
    if (typeof capacitor?.isNativePlatform === "function") {
      isNative = Boolean(capacitor.isNativePlatform());
    }
  } catch {
    // A missing or broken native bridge must degrade to the safe web profile.
    platform = "web";
    isNative = false;
  }

  if (!isNative) platform = "web";
  return Object.freeze({
    platform,
    isNative,
    isAndroid: isNative && platform === "android",
    applicationId: "bw.sovereignos.console",
    delivery: isNative ? "capacitor-native-client" : "web-client",
  });
}

export function resolveDeviceCapability(
  name,
  { runtime = detectDeviceRuntime(), plugins = {}, permissions = {} } = {},
) {
  if (!DEVICE_CAPABILITIES.includes(name)) {
    return Object.freeze({ name, available: false, status: "unsupported", permission: "not-requested" });
  }
  if (!runtime?.isNative) {
    return Object.freeze({ name, available: false, status: "web-fallback", permission: "not-requested" });
  }

  const plugin = plugins[name];
  if (!plugin) {
    return Object.freeze({ name, available: false, status: "not-installed", permission: "not-requested" });
  }

  const permission = permissions[name] || "not-requested";
  if (permission === "denied" || permission === "restricted") {
    return Object.freeze({ name, available: false, status: "permission-denied", permission });
  }
  if (permission !== "granted") {
    return Object.freeze({ name, available: false, status: "permission-required", permission });
  }

  return Object.freeze({ name, available: true, status: "ready", permission: "granted" });
}
