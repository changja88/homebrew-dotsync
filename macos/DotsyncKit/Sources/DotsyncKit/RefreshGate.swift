import Foundation
import os

/// One refresh at a time, for each tool: a caller that arrives while one runs waits for it
/// and gets the same file. People press the widget's ↻ again while it works,
/// and launching the app for ↻ also starts the window's refresh.
public actor RefreshGate {
    /// The one the app's window and the widget's buttons share.
    public static let shared = RefreshGate()
    /// Codex's accounts: their refresh need not wait for Claude's.
    public static let codex = RefreshGate()

    public static func of(_ tool: AccountTool) -> RefreshGate {
        switch tool {
        case .claude: shared
        case .codex: codex
        }
    }

    private var running: Task<UsageFile, Never>?
    /// `running != nil`, readable without awaiting the actor.
    private nonisolated let busy = OSAllocatedUnfairLock(initialState: false)

    public init() {}

    /// A refresh is under way. The app asks this from
    /// `applicationShouldTerminate`, which can't await.
    public nonisolated var isRunning: Bool { busy.withLock { $0 } }

    public func refresh(_ service: AccountService) async -> UsageFile {
        if let running { return await running.value }
        let task = Task { await service.refresh() }
        running = task
        busy.withLock { $0 = true }
        let file = await task.value
        running = nil
        busy.withLock { $0 = false }
        return file
    }

    /// Before the app quits: lets a running refresh finish and save, so the
    /// widget isn't left on 조회 중… without the result. Past `limit` it is
    /// cancelled instead, which puts usage.json back as it was.
    public func settle(within limit: Duration) async {
        guard let running else { return }
        let deadline = Task {
            try await Task.sleep(for: limit)
            running.cancel()
        }
        _ = await running.value
        deadline.cancel()
    }
}
