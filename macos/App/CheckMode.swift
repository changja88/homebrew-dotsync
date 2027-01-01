import AppKit
import DotsyncKit
import os

/// What launchd runs on every change in the app group folder, and on a timer
/// while Codex's accounts are switched: decide for each tool, and wake the app
/// only when it has work. It never starts NSApplication.
enum CheckMode {
    static func run() -> Int32 {
        // Claude's first: it takes no time, and Codex's may take seconds.
        max(checkClaude(), checkCodex())
    }

    /// Codex writes its numbers down for nobody, so the check reads them
    /// itself, without the app: every few minutes while Codex works. That
    /// writes to the folder and wakes the check once more, which then finds
    /// nothing due.
    private static func checkCodex() -> Int32 {
        guard let store = AutoSwitchStore.shared(.codex), let accounts = AccountService.standard(.codex) else { return 0 }
        let now = Date()
        let home = FileManager.default.homeDirectoryForCurrentUser
        guard AutoSwitchRules.codexProbeIsDue(store.loadSettings(), file: accounts.current(),
                                              lastUse: CodexActivity.lastUse(home: home), now: now) else { return 0 }
        try? store.updateSettings { $0.lastRefetchAt = now }
        let done = DispatchSemaphore(value: 0)
        let needsSwitch = OSAllocatedUnfairLock(initialState: false)
        Task.detached {
            let file = await accounts.refresh()
            needsSwitch.withLock { $0 = AutoSwitchRules.codexNeedsSwitch(file, now: Date()) }
            done.signal()
        }
        done.wait()
        return needsSwitch.withLock { $0 } ? wake(.switchNow, .codex) : 0
    }

    /// Reads usage.json, live-usage.json and auto-switch.json, and writes
    /// nothing to the folder — a write would wake the check again.
    private static func checkClaude() -> Int32 {
        guard let usage = UsageStore.shared(), let autoSwitch = AutoSwitchStore.shared() else { return 0 }
        let decision = AutoSwitchRules.decide(autoSwitch.loadSettings(), file: usage.load() ?? .empty,
                                              live: usage.loadLive(), now: Date())
        switch decision {
        case .none: return 0
        case .switchNow: return wake(.switchNow, .claude)
        case .refetch: return wake(.refetch, .claude)
        }
    }

    /// Opens the auto-switch link in this copy of the app (spike 1c): hidden
    /// when it isn't running yet, and never brought to the front.
    private static func wake(_ request: AutoSwitchRequest, _ tool: AccountTool) -> Int32 {
        let bundleID = Bundle.main.bundleIdentifier ?? AutoSwitchAgent.appBundleID
        let running = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
            .contains { $0.processIdentifier != getpid() }
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = false
        configuration.hides = !running
        let done = DispatchSemaphore(value: 0)
        let failed = OSAllocatedUnfairLock(initialState: false)
        NSWorkspace.shared.open([AppLink.autoSwitch(request, tool).url], withApplicationAt: Bundle.main.bundleURL,
                                configuration: configuration) { _, error in
            if error != nil { failed.withLock { $0 = true } }
            done.signal()
        }
        guard done.wait(timeout: .now() + 10) == .success else { return 1 }
        return failed.withLock { $0 } ? 1 : 0
    }
}
