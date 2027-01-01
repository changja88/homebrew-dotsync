import Foundation

/// When Codex was last at work on this Mac. Codex tells nobody how much of
/// the limits its answers used, as Claude's status line does, so the
/// auto-switch checker asks on a timer — but only after Codex has worked.
public enum CodexActivity {
    /// Every Codex writes its log database while it works, `codex exec
    /// --ephemeral` too, which leaves no session behind. nil when it is not
    /// there (an update may rename it): then nothing says Codex was idle.
    public static func lastUse(home: URL) -> Date? {
        ["logs_2.sqlite", "logs_2.sqlite-wal"].compactMap { name in
            let file = home.appendingPathComponent(".codex/\(name)")
            return try? FileManager.default.attributesOfItem(atPath: file.path)[.modificationDate] as? Date
        }.max()
    }
}
