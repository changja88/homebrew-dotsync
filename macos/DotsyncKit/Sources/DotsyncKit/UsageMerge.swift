import Foundation

/// How usage.json changes. The spec's merge rule: a probe that failed keeps
/// the account's last good values (and their time); a lost login clears them.
public enum UsageMerge {
    public static func merge(previous: UsageFile?, report: UsageReport) -> UsageFile {
        let before = Dictionary(
            (previous?.accounts ?? []).map { ($0.name, $0) }, uniquingKeysWith: { first, _ in first })
        let accounts = report.accounts.map { account -> AccountUsage in
            var merged = account
            switch account.status {
            case .ok:
                merged.fetchedAt = report.fetchedAt
            case .loginRequired:
                merged.fiveHour = nil
                merged.sevenDay = nil
                merged.fetchedAt = nil
                merged.loginExpiresAt = nil
            case .error:
                // Read from the Keychain, not the probe; usually still fresh.
                merged.loginExpiresAt = account.loginExpiresAt ?? before[account.name]?.loginExpiresAt
                if let old = before[account.name], old.fetchedAt != nil {
                    merged.fiveHour = old.fiveHour
                    merged.sevenDay = old.sevenDay
                    merged.fetchedAt = old.fetchedAt
                } else {
                    merged.fetchedAt = nil
                }
            }
            return merged
        }
        return UsageFile(
            version: 1, fetchedAt: report.fetchedAt, lastError: nil, active: report.active,
            unsavedSeat: report.unsavedSeat, accounts: accounts)
    }

    /// `file` with the active account's windows from Claude's status line where
    /// those are later. The snapshot names no account: right after a switch
    /// Claude may still hand over the previous account's numbers, so they count
    /// as the active one's only when their weekly reset is the one its probe
    /// saw. Only for drawing; usage.json keeps what dotsync read.
    public static func withLive(_ file: UsageFile, _ live: LiveUsage?) -> UsageFile {
        guard let live, liveMatchesActive(file, live),
              let index = file.accounts.firstIndex(where: { $0.name == file.active })
        else { return file }
        var copy = file
        copy.accounts[index].fiveHour = later(copy.accounts[index].fiveHour, live.fiveHour)
        copy.accounts[index].sevenDay = later(copy.accounts[index].sevenDay, live.sevenDay)
        return copy
    }

    /// The snapshot is the active account's: the account reads, and the
    /// snapshot's weekly reset is the one its probe saw.
    public static func liveMatchesActive(_ file: UsageFile, _ live: LiveUsage?) -> Bool {
        guard let live,
              let account = file.activeAccount,
              account.status == .ok,
              let liveWeek = live.sevenDay?.resetsAt,
              let probedWeek = account.sevenDay?.resetsAt
        else { return false }
        return sameReset(liveWeek, probedWeek)
    }

    /// The active account's snapshot says clearly less than its probe in one
    /// of the same windows. Either an idle session rewrote old numbers, or
    /// Claude lowered the account's use within the window (on 2026-12-02 a new
    /// account read 87% at 18:49 and 51% at 19:57, same reset). `withLive`
    /// keeps drawing the larger one; only another probe tells which is true.
    public static func liveIsBelowProbe(_ file: UsageFile, _ live: LiveUsage?) -> Bool {
        guard let live, liveMatchesActive(file, live), let account = file.activeAccount else { return false }
        return fell(account.fiveHour, live.fiveHour) || fell(account.sevenDay, live.sevenDay)
    }

    /// The snapshot already holds the active account's latest numbers, so
    /// drawing again shows them without a probe.
    public static func liveIsCurrent(_ file: UsageFile, _ live: LiveUsage?) -> Bool {
        liveMatchesActive(file, live) && !liveIsBelowProbe(file, live)
    }

    /// Claude's status line and its get_usage round the same use apart (50
    /// there, 51 here): a one-point gap is no fall.
    static let roundingGap = 1

    private static func fell(_ probed: UsageWindow?, _ live: UsageWindow?) -> Bool {
        guard let probed, let probedReset = probed.resetsAt, let live, let liveReset = live.resetsAt,
              sameReset(liveReset, probedReset)
        else { return false }
        return probed.percent - live.percent > roundingGap
    }

    /// The later of a probed window and a live one. claude-hud stamps the time
    /// it writes, not when Claude counted, so an idle session can rewrite its
    /// old numbers as new; within one window usage only goes up, so the larger
    /// percent is the later. A later window wins and an earlier one is stale.
    private static func later(_ probed: UsageWindow?, _ live: UsageWindow?) -> UsageWindow? {
        guard let live, let liveReset = live.resetsAt else { return probed }
        guard let probed, let probedReset = probed.resetsAt else { return live }
        if sameReset(liveReset, probedReset) {
            return live.percent > probed.percent ? live : probed
        }
        return liveReset > probedReset ? live : probed
    }

    /// Claude says 09:00:00 where dotsync's probe says 08:59:59.
    private static func sameReset(_ one: Date, _ other: Date) -> Bool {
        abs(one.timeIntervalSince(other)) <= 60
    }

    /// The whole refresh failed: keep what was shown and say why.
    public static func failed(previous: UsageFile?, message: String) -> UsageFile {
        var file = previous ?? .empty
        file.lastError = message
        file.refreshingSince = nil
        return file
    }

    /// A refresh started; what was shown stays until it ends.
    public static func refreshing(_ file: UsageFile?, since start: Date) -> UsageFile {
        var copy = file ?? .empty
        copy.refreshingSince = start
        return copy
    }

    /// Claude now uses `name`; its usage comes with the next refresh.
    public static func switched(_ file: UsageFile, to name: String) -> UsageFile {
        var copy = file
        copy.active = name
        copy.unsavedSeat = nil
        copy.lastError = nil
        return copy
    }

    public static func renamed(_ file: UsageFile, _ info: AccountInfo) -> UsageFile {
        var copy = file
        for index in copy.accounts.indices where copy.accounts[index].name == info.name {
            copy.accounts[index].label = info.label
        }
        return copy
    }

    public static func removed(_ file: UsageFile, _ name: String) -> UsageFile {
        var copy = file
        copy.accounts.removeAll { $0.name == name }
        return copy
    }
}
