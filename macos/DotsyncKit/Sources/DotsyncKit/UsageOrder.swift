import Foundation

/// The orders the window's account list offers. The window and the widgets
/// share the chosen one (`UsageStore.loadSort`).
public enum UsageSort: String, Codable, CaseIterable, Sendable {
    case mostLeft, leastLeft, resetSoonest, resetLatest
}

public enum UsageOrder {
    /// Three parts, in every order: the accounts with some of the week left,
    /// then those whose week is used up, then those with no weekly figure
    /// (not read yet, logged out). `sort` orders each part by itself:
    /// - `mostLeft`, `leastLeft`: by what is left of the week. A week whose
    ///   reset passed counts as unused; used-up weeks all have nothing left.
    /// - `resetSoonest`, `resetLatest`: by the weekly reset, a week with no
    ///   reset time last.
    /// Ties go to the sooner weekly reset, then the label.
    public static func sorted(_ accounts: [AccountUsage], by sort: UsageSort = .mostLeft, now: Date) -> [AccountUsage] {
        accounts.sorted { key($0, by: sort, now: now) < key($1, by: sort, now: now) }
    }

    private static func key(_ account: AccountUsage, by sort: UsageSort, now: Date)
        -> (part: Int, rank: Double, reset: Date, label: String) {
        guard account.status != .loginRequired, let week = account.sevenDay else {
            return (2, 0, .distantFuture, account.label)
        }
        let isFull = UsageText.isFull(week, now: now)
        let used = isFull || UsageText.isReset(week, now: now) ? 0 : Double(week.percent)
        let resetTime = week.resetsAt?.timeIntervalSinceReferenceDate
        let rank = switch sort {
        case .mostLeft: used
        case .leastLeft: -used
        case .resetSoonest: resetTime ?? .infinity
        case .resetLatest: resetTime.map { -$0 } ?? .infinity
        }
        return (isFull ? 1 : 0, rank, week.resetsAt ?? .distantFuture, account.label)
    }
}
