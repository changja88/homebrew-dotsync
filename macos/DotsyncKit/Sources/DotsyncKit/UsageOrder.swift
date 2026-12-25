import Foundation

/// The orders the window's account list offers. The window remembers the
/// chosen one by its raw value.
public enum UsageSort: String, CaseIterable, Sendable {
    case mostLeft, leastLeft, resetSoonest, resetLatest
}

public enum UsageOrder {
    /// Accounts with no weekly figure (not read yet, logged out) come last in
    /// every order. The rest:
    /// - `mostLeft`: most of the week left first (a week whose reset passed
    ///   counts as unused), then the used-up weeks.
    /// - `leastLeft`: the used-up weeks, then the least left first.
    /// - `resetSoonest`, `resetLatest`: by the weekly reset, used up or not; a
    ///   week with no reset time after those with one.
    /// Ties go to the sooner weekly reset, then the label.
    public static func sorted(_ accounts: [AccountUsage], by sort: UsageSort = .mostLeft, now: Date) -> [AccountUsage] {
        accounts.sorted { key($0, by: sort, now: now) < key($1, by: sort, now: now) }
    }

    private static func key(_ account: AccountUsage, by sort: UsageSort, now: Date)
        -> (group: Int, rank: Double, reset: Date, label: String) {
        guard account.status != .loginRequired, let week = account.sevenDay else {
            return (2, 0, .distantFuture, account.label)
        }
        let reset = week.resetsAt ?? .distantFuture
        let isFull = UsageText.isFull(week, now: now)
        let used = isFull || UsageText.isReset(week, now: now) ? 0 : Double(week.percent)
        let hasReset = week.resetsAt != nil
        switch sort {
        case .mostLeft: return (isFull ? 1 : 0, used, reset, account.label)
        case .leastLeft: return (isFull ? 0 : 1, -used, reset, account.label)
        case .resetSoonest: return (hasReset ? 0 : 1, reset.timeIntervalSinceReferenceDate, reset, account.label)
        case .resetLatest: return (hasReset ? 0 : 1, -reset.timeIntervalSinceReferenceDate, reset, account.label)
        }
    }
}
