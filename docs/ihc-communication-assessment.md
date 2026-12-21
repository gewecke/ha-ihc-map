# IHC communication assessment

## Decision

Keep `ihcsdk==2.8.14` for now. It already covers the SOAP protocol, segmented
project download, typed runtime operations, connection pooling, and runtime
notifications needed by the integration's current product-output scope. HCS's
Swift client is useful as a reference for lifecycle and recovery behavior, but
the comparison does not justify replacing the SDK.

Revisit an HCS-style native communication layer or an SDK fork only if
`ihcsdk` causes concrete problems. Examples include persistent notification
recovery failures, controller timeouts under HTTPS load, or inability to
reconcile project changes safely.

This assessment is based on the HCS communication handoff and the corresponding
HCS source. It is a source review; no controller requests or code changes were
made for the comparison.

## Checklist

### 1. Session, cookies, and authentication

**Already supported:** Each HA config entry owns one `IHCController`, one
`IHCSoapClient`, and one reusable `requests.Session`. The session owns the
controller cookies, and its requests use the same credentials. This is a good
fit for the current one-controller, one-subscription-owner design.

**Gap:** The SDK serializes authentication with a lock, but concurrent failures
can still cause sequential logins. Its wrapper may reauthenticate and repeat an
operation after a false result without distinguishing a session rejection from
a transport error or an explicit controller rejection. HCS identifies SOAP
faults and HTTP 401, coalesces authentication, and retries once after a known
session rejection.

**Recommendation:** Keep the single SDK session. If authentication trouble
appears, patch the SDK to report failure causes and coalesce reauthentication.
Retry only operations known to be safe; do not retry an entire pulse.

### 2. HTTP pool and long polls

**Already supported:** The integration configures one host pool with up to
eight connections. A notification long poll consumes one connection, leaving
the others available for commands.

**Gap:** HCS adds a FIFO lane for short HTTPS requests to reduce simultaneous
cold TLS handshakes. The SDK-backed integration does not serialize those short
requests. HCS's handoff reports a performance improvement, but provides no
controlled benchmark.

**Recommendation:** Do not add scheduling preemptively. If HTTPS controller
timeouts or handshake delays recur under concurrent activity, test a
short-request lane in an SDK fork or integration-owned transport wrapper.

### 3. Subscription queue, snapshots, and recovery

**Already supported:** `ihcsdk` owns one notification thread and queue per
controller. It batches delayed resource registrations and dispatches changed
values to the integration. HA forwards those deltas directly to the output
coordinator. The five-minute refresh is a recovery fallback.

The SDK and HCS common runtime wait helper both use the SOAP action
`getResourceValue` with the `waitForResourceValueChanges1` parameter. HCS uses
`waitForResourceValueChanges` for its room-setting path. This existing quirk is
not a difference to correct without controller testing.

**Gap:** HA reads its first snapshot before it registers notifications. A
change in that interval can be missed until the fallback refresh. On SDK
reauthentication, subscriptions are enabled again, but HA is not told to fetch
a fresh snapshot. HCS consumers subscribe, take a snapshot, merge notification
deltas, then repeat after recovery.

**Recommendation:** If recovery issues arise, extend `ihcsdk` with an
acknowledged batch-subscribe operation and a reconnect signal. Then subscribe,
read a baseline snapshot, merge deltas, and resnapshot after recovery while
keeping one queue owner per controller entry.

### 4. Timeouts, backoff, unload, and stale work

**Already supported:** The SDK has connection and read timeouts, and its
notification wait adds its server wait duration to the read timeout. The
integration shuts down the coordinator on unload and calls SDK disconnect.

**Gap:** The integration's adapter sets `max_retries=0`. The SDK retries
reauthentication every ten seconds for up to 30 seconds for ordinary failures;
its notification thread can retry indefinitely until stopped. Disconnect
joins for five seconds but cannot reliably cancel a blocked request. The
integration does not gate late notification callbacks by config-entry
generation. HCS uses cancellation and generation checks to reject stale work.

**Recommendation:** If unload/reload or recovery problems appear, add bounded
notification cancellation and a generation check in the integration or SDK.
Keep network retries off for writes unless their retry safety is explicit.

### 5. HTTP/HTTPS, ports, and firmware compatibility

**Already supported:** The integration accepts explicit HTTP or HTTPS, preserves
custom ports, rejects non-root paths and embedded credentials, and accepts the
controller's self-signed HTTPS certificate. HCS also accepts custom ports and
defaults a bare host to HTTPS.

**Gap:** The integration requires a scheme; HCS accepts a bare host. The SDK
request path also lacks HCS's same-origin redirect guard. Older controller
firmware compatibility has not been evaluated by this source review.

**Recommendation:** Keep the current explicit scheme behavior unless setup
feedback justifies a bare-host HTTPS default. Consider same-origin redirect
enforcement if the SDK request layer is changed. Test protocol changes against
the target firmware first.

### 6. Project changes and entity reconciliation

**Already supported:** The SDK downloads projects in segments and passes the
transfer revisions to each segment request.

**Gap:** The SDK caches the downloaded project in the controller object and
does not monitor transfer revisions. HA discovers entities at entry setup and
does not reconcile them when another client uploads a changed project. HCS
checks `(projectMajorRevision, projectMinorRevision, projectID)` while ready
and signals refresh after a change or reconnect. These transfer revisions are
not the `.vis` ID1/ID2 fields.

**Recommendation:** Add project-revision monitoring and resource reconciliation
in a later integration milestone. Preserve HA entity IDs from IHC resource IDs
when names or locations change, and define removal behavior separately.

### 7. Types, units, and pulse behavior

**Already supported:** The SDK parses booleans, integers, floats, enums,
timers, dates, and times, and supports several typed writes. The current
integration retains Boolean and integer output values; that covers the
existing on/off outputs and integer dimmer levels.

**Gap:** Future sensors, inputs, and function-block resources will need broader
typed values and unit handling. The SDK's `cycle_bool_value` sends On and Off
in one batch, so it is not a held press. The current HA integration does not
expose pulse controls.

**Recommendation:** Expand the HA value model only as new entity types are
implemented. For momentary controls, use distinct press and release operations
with a bounded release path; do not use `cycle_bool_value`.

## References

- Current dependency pin: `custom_components/ihc_mapper/manifest.json`.
- Current connection and TLS setup: `custom_components/ihc_mapper/controller.py`.
- Current output snapshot and notification flow: `custom_components/ihc_mapper/__init__.py` and `custom_components/ihc_mapper/coordinator.py`.
- HCS source reviewed: `outputs/HCS/HCS/ControllerClient.swift`, `ControllerConnectionManager.swift`, `ControllerTransportPool.swift`, `ControllerServerProfiles.swift`, and subscription consumers in `HCSApp.swift`.
- Pinned SDK source: [PythonIhcSdk v2.8.14](https://github.com/dingusdk/PythonIhcSdk/tree/v2.8.14).
