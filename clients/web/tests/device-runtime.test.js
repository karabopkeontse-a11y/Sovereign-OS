import test from "node:test";
import assert from "node:assert/strict";
import {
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

test("native capabilities are unavailable until a plugin and permission are present", () => {
  const runtime = { platform: "android", isNative: true, isAndroid: true };
  const calls = [];
  const plugin = { requestPermissions: () => calls.push("permission-requested") };

  const missing = resolveDeviceCapability("device.secure-storage", { runtime });
  const needsPermission = resolveDeviceCapability("device.biometrics", {
    runtime,
    plugins: { "device.biometrics": plugin },
  });
  const denied = resolveDeviceCapability("device.biometrics", {
    runtime,
    plugins: { "device.biometrics": plugin },
    permissions: { "device.biometrics": "denied" },
  });
  const ready = resolveDeviceCapability("device.biometrics", {
    runtime,
    plugins: { "device.biometrics": plugin },
    permissions: { "device.biometrics": "granted" },
  });

  assert.equal(missing.status, "not-installed");
  assert.equal(needsPermission.status, "permission-required");
  assert.equal(denied.status, "permission-denied");
  assert.equal(ready.available, true);
  assert.deepEqual(calls, [], "capability discovery must never request permission");
});

test("web fallback and unknown capabilities remain unavailable", () => {
  assert.equal(
    resolveDeviceCapability("device.inference", { runtime: { isNative: false } }).status,
    "web-fallback",
  );
  assert.equal(
    resolveDeviceCapability("device.root-shell", { runtime: { isNative: true }, plugins: {} }).status,
    "unsupported",
  );
  assert.ok(DEVICE_CAPABILITIES.includes("device.secure-storage"));
  assert.ok(!DEVICE_CAPABILITIES.includes("device.root-shell"));
});
