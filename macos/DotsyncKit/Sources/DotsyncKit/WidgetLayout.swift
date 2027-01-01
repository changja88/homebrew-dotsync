import Foundation

/// What the large widget shows (approved mockup v16 ③): the account in use
/// on top, the others below in the order chosen in the window, the rest as
/// "외 n개".
public struct WidgetLayout: Equatable, Sendable {
    public enum RowKind: Equatable, Sendable {
        case metrics
        /// Weekly use 98 %+: only "<date> 초기화", on a red-tinted row.
        case fullWeek(Date)
        case loginLost
    }

    /// Rows that fit roomily under the in-use card on the large widget; the
    /// rest is "외 n개".
    public static let maxRows = 3
    /// Rows beside the in-use card on the extra large widget, and on the
    /// list-only widget: the other seven of eight accounts.
    public static let extraLargeRows = 7
    /// Rows on the medium list-only widget, with "외 n개" under them.
    public static let mediumRows = 2

    public var current: AccountUsage?
    public var unsavedSeat: UnsavedSeat?
    public var rows: [AccountUsage]
    public var hidden: Int
    /// Claude is on a login no saved account holds: switching from the
    /// widget would drop it, so "사용" opens the app's confirm sheet instead.
    public var switchNeedsConfirmation: Bool
    /// No "사용" while auto switch is on: it alone switches (spec 5.8).
    public var showsUseButtons: Bool

    /// `moreTakesARow`: "외 n개" sits under the rows and has no room of its
    /// own (the list-only widget), so when accounts are left over it takes
    /// the last row's place.
    public init(file: UsageFile, now: Date, sort: UsageSort = .mostLeft, maxRows: Int = WidgetLayout.maxRows,
                moreTakesARow: Bool = false, autoSwitchOn: Bool = false) {
        current = file.activeAccount
        unsavedSeat = current == nil ? file.unsavedSeat : nil
        let others = UsageOrder.sorted(file.accounts.filter { $0.name != file.active }, by: sort, now: now)
        let shown = moreTakesARow && others.count > maxRows ? maxRows - 1 : maxRows
        rows = Array(others.prefix(shown))
        hidden = others.count - rows.count
        switchNeedsConfirmation = unsavedSeat != nil
        showsUseButtons = !autoSwitchOn
    }

    public static func kind(of account: AccountUsage, now: Date) -> RowKind {
        if account.status == .loginRequired { return .loginLost }
        if UsageText.isFull(account.sevenDay, now: now), let reset = account.sevenDay?.resetsAt {
            return .fullWeek(reset)
        }
        return .metrics
    }

    /// A timeline covers a day; WidgetKit asks for the next one after it.
    public static let timelineSpan: TimeInterval = 86_400

    /// How often a widget showing the account in use reads Claude's status
    /// line again: the system draws a widget only from its timeline, and keeps
    /// reloads to 40–70 a day, "every 15 to 60 minutes" (WidgetKit, "Keeping
    /// a widget up to date").
    public static let liveReload: TimeInterval = 15 * 60

    /// When WidgetKit should ask for the next timeline. The other accounts
    /// change only at their resets, which the timeline already has entries for,
    /// and when the hours of a login's last day change ("5시간 남음"), which
    /// would take too many entries.
    public static func nextReload(after now: Date, showsInUse: Bool, file: UsageFile = .empty) -> Date {
        if showsInUse { return now.addingTimeInterval(liveReload) }
        var next = now.addingTimeInterval(timelineSpan)
        for expiry in file.accounts.compactMap(\.loginExpiresAt) where expiry > now {
            let left = expiry.timeIntervalSince(now)
            let intoTheHour = left.truncatingRemainder(dividingBy: 3_600)
            let change = left > 86_400 ? left - 86_400 : intoTheHour > 0 ? intoTheHour : 3_600
            next = min(next, now.addingTimeInterval(change))
        }
        return next
    }

    /// When the widget looks different without new data: now, each reset in
    /// the coming day (its countdown turns into 초기화됨), a login's warning (from
    /// three days before, a day at a time) and the end of a 조회 중 mark an app
    /// left behind. Remaining times count down by themselves, so a
    /// handful of entries replaces one a minute — WidgetKit renders every
    /// entry on each reload, and sixty of them took seconds and got too big.
    public static func timelineDates(for files: [UsageFile], now: Date) -> [Date] {
        [now] + Set(files.flatMap { timelineDates(for: $0, now: now).dropFirst() }).sorted()
    }

    public static func timelineDates(for file: UsageFile, now: Date) -> [Date] {
        let windows = file.accounts.flatMap { [$0.fiveHour, $0.sevenDay] }
            + [file.unsavedSeat?.fiveHour, file.unsavedSeat?.sevenDay]
        var changes = windows.compactMap { $0?.resetsAt }
        for expiry in file.accounts.compactMap(\.loginExpiresAt) {
            changes += [3, 2, 1, 0].map { expiry.addingTimeInterval(-86_400 * $0) }
        }
        if file.isRefreshing(at: now), let start = file.refreshingSince {
            changes.append(start.addingTimeInterval(UsageFile.refreshLimit))
        }
        let end = now.addingTimeInterval(timelineSpan)
        return [now] + Set(changes.filter { $0 > now && $0 < end }).sorted()
    }
}
