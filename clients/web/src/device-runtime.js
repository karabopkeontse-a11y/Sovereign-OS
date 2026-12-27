/**
 * SovereignOS device boundary.
 *
 * Native adapters are registered by the host application. This module only
 * validates their public method contract and supplied permission state; it
 * never invokes a plugin or requests a permission during discovery.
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

/**
 * Stable adapter contracts. Native implementations must expose these methods
 * and keep permission prompts inside explicit, user-initiated feature flows.
 */
export const CAPABILITY_CONTRACTS = Object.freeze({
  "device.identity": Object.freeze({ methods: Object.freeze(["getAppInfo"]), permission: "none" }),
  "device.secure-storage": Object.freeze({ methods: Object.freeze(["get", "set", "remove"]), permission: "none" }),
  "device.biometrics": Object.freeze({ methods: Object.freeze(["authenticate"]), permission: "none" }),
  "device.notifications": Object.freeze({ methods: Object.freeze(["schedule", "cancel"]), permission: "runtime" }),
  "device.share": Object.freeze({ methods: Object.freeze(["share"]), permission: "none" }),
  "device.health": Object.freeze({ methods: Object.freeze(["query"]), permission: "runtime" }),
  "device.inference": Object.freeze({ methods: Object.freeze(["generate", "dispose"]), permission: "none" }),
});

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
  const contract = CAPABILITY_CONTRACTS[name];
  if (!contract) {
    return Object.freeze({ name, available: false, status: "unsupported", permission: "not-required" });
  }
  if (!runtime?.isNative) {
    return Object.freeze({ name, available: false, status: "web-fallback", permission: "not-required" });
  }

  // Require an own, object-valued registration. Inherited properties are not
  // trusted as plugin registrations.
  const plugin = Object.hasOwn(plugins, name) ? plugins[name] : null;
  if (!plugin || typeof plugin !== "object") {
    return Object.freeze({ name, available: false, status: "not-installed", permission: "not-required" });
  }
  if (!contract.methods.every(method => typeof plugin[method] === "function")) {
    return Object.freeze({ name, available: false, status: "plugin-invalid", permission: "not-required" });
  }

  if (contract.permission === "none") {
    return Object.freeze({ name, available: true, status: "ready", permission: "not-required" });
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
