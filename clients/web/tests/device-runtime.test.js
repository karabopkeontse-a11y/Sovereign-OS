import test from "node:test";
import assert from "node:assert/strict";
import {
  CAPABILITY_CONTRACTS,
  DEVICE_CAPABILITIES,
  detectDeviceRuntime,
  resolveDeviceCapability,
} from "../src/device-runtime.js";

test("device runtime distinguishes browser, Android and other native hosts", () => {
  const browser = detectDeviceRuntime(undefined);
  const android = detectDeviceRuntime({
    getPlatform: () => "android",
    isNativePlatform: () => true,
  });
  const ios = detectDeviceRuntime({
    getPlatform: () => "ios",
    isNativePlatform: () => true,
  });

  assert.equal(browser.platform, "web");
  assert.equal(browser.isNative, false);
  assert.equal(android.isAndroid, true);
  assert.equal(android.applicationId, "bw.sovereignos.console");
  assert.equal(ios.isNative, true);
  assert.equal(ios.isAndroid, false);
});

test("a broken native bridge fails closed to the web client", () => {
  const runtime = detectDeviceRuntime({
    getPlatform: () => { throw new Error("bridge unavailable"); },
    isNativePlatform: () => true,
  });
  assert.deepEqual(
    { platform: runtime.platform, isNative: runtime.isNative, isAndroid: runtime.isAndroid },
    { platform: "web", isNative: false, isAndroid: false },
  );
});

test("native capabilities require a valid registered adapter contract", () => {
  const runtime = { platform: "android", isNative: true, isAndroid: true };
  const invalid = resolveDeviceCapability("device.biometrics", {
    runtime,
    plugins: { "device.biometrics": { requestPermissions() {} } },
  });
  const valid = resolveDeviceCapability("device.biometrics", {
    runtime,
    plugins: { "device.biometrics": { authenticate() {} } },
  });

  assert.equal(invalid.status, "plugin-invalid");
  assert.equal(invalid.available, false);
  assert.equal(valid.status, "ready");
  assert.equal(valid.permission, "not-required");
});

test("runtime permissions are explicit and never requested during discovery", () => {
  const runtime = { platform: "android", isNative: true, isAndroid: true };
  const calls = [];
  const plugin = {
    schedule() {},
    cancel() {},
    requestPermissions() { calls.push("permission-requested"); },
  };
  const missing = resolveDeviceCapability("device.notifications", { runtime });
  const needsPermission = resolveDeviceCapability("device.notifications", {
    runtime,
    plugins: { "device.notifications": plugin },
  });
  const denied = resolveDeviceCapability("device.notifications", {
    runtime,
    plugins: { "device.notifications": plugin },
    permissions: { "device.notifications": "denied" },
  });
  const ready = resolveDeviceCapability("device.notifications", {
    runtime,
    plugins: { "device.notifications": plugin },
    permissions: { "device.notifications": "granted" },
  });

  assert.equal(missing.status, "not-installed");
  assert.equal(needsPermission.status, "permission-required");
  assert.equal(denied.status, "permission-denied");
  assert.equal(ready.status, "ready");
  assert.deepEqual(calls, [], "capability discovery must never request permission");
});

test("capabilities without Android runtime permissions do not block on permission state", () => {
  const runtime = { platform: "android", isNative: true, isAndroid: true };
  const secureStorage = { get() {}, set() {}, remove() {} };
  const result = resolveDeviceCapability("device.secure-storage", {
    runtime,
    plugins: { "device.secure-storage": secureStorage },
  });
  assert.equal(result.available, true);
  assert.equal(result.permission, "not-required");
});

test("web fallback, inherited plugins and unknown capabilities remain unavailable", () => {
  assert.equal(
    resolveDeviceCapability("device.inference", { runtime: { isNative: false } }).status,
    "web-fallback",
  );
  assert.equal(
    resolveDeviceCapability("device.root-shell", { runtime: { isNative: true }, plugins: {} }).status,
    "unsupported",
  );
  const inherited = Object.create({ "device.biometrics": { authenticate() {} } });
  assert.equal(
    resolveDeviceCapability("device.biometrics", {
      runtime: { isNative: true },
      plugins: inherited,
    }).status,
    "not-installed",
  );
  assert.ok(DEVICE_CAPABILITIES.includes("device.secure-storage"));
  assert.ok(CAPABILITY_CONTRACTS["device.inference"].methods.includes("generate"));
  assert.ok(!DEVICE_CAPABILITIES.includes("device.root-shell"));
});
