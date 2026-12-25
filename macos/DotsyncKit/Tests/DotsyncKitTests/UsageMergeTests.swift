import Foundation
import Testing
@testable import DotsyncKit

func account(_ name: String, _ status: AccountStatus = .ok, week: Date? = nil,
             five: Int = 10, fetchedAt: Date? = nil, error: String? = nil) -> AccountUsage {
    AccountUsage(name: name, label: name, email: "\(name)@x", status: status, error: error,
                 fiveHour: status == .loginRequired ? nil : UsageWindow(percent: five, resetsAt: after(hours: 2)),
                 sevenDay: status == .loginRequired ? nil : UsageWindow(percent: 20, resetsAt: week),
                 fetchedAt: fetchedAt)
}

func report(_ accounts: [AccountUsage], active: String? = nil, at: Date = now) -> UsageReport {
    UsageReport(fetchedAt: at, active: active, unsavedSeat: nil, accounts: accounts)
}

func account(_ name: String, weekUsed percent: Int, resets: Date?) -> AccountUsage {
    var account = account(name, week: resets)
    account.sevenDay?.percent = percent
    return account
}

@Test func mostOfTheWeekLeftComesFirst() {
    let sorted = UsageOrder.sorted([
        account("a", weekUsed: 60, resets: after(days: 1)),
        account("b", weekUsed: 10, resets: after(days: 3)),
        account("c", weekUsed: 35, resets: after(days: 2)),
    ], now: now)
    #expect(sorted.map(\.name) == ["b", "c", "a"])
}

@Test func usedUpWeeksFollowSoonestResetFirstThenTheUnreadable() {
    var unread = account("unread")
    unread.sevenDay = nil
    let sorted = UsageOrder.sorted([
        account("lost", .loginRequired),
        account("full-late", weekUsed: 100, resets: after(days: 4)),
        unread,
        account("full-soon", weekUsed: 99, resets: after(days: 1)),
        account("busy", weekUsed: 90, resets: after(days: 5)),
    ], now: now)
    #expect(sorted.map(\.name) == ["busy", "full-soon", "full-late", "lost", "unread"])
}

@Test func aWeekWhoseResetPassedCountsAsUnused() {
    let sorted = UsageOrder.sorted([
        account("fresh", weekUsed: 5, resets: after(days: 2)),
        account("stale", weekUsed: 100, resets: after(minutes: -5)),
    ], now: now)
    #expect(sorted.map(\.name) == ["stale", "fresh"])
}

@Test func equalWeeksGoBySoonerResetThenLabel() {
    let sorted = UsageOrder.sorted([
        account("x", weekUsed: 20, resets: after(days: 2)),
        account("z", weekUsed: 20, resets: after(days: 1)),
        account("y", weekUsed: 20, resets: after(days: 1)),
    ], now: now)
    #expect(sorted.map(\.name) == ["y", "z", "x"])
}

/// Two weeks in use, two used up, one whose reset is unknown, and two with
/// nothing to sort by.
private func mixedAccounts() -> [AccountUsage] {
    var unread = account("unread")
    unread.sevenDay = nil
    return [
        account("lost", .loginRequired),
        account("half", weekUsed: 50, resets: after(days: 2)),
        account("full-late", weekUsed: 100, resets: after(days: 4)),
        account("undated", weekUsed: 0, resets: nil),
        unread,
        account("full-soon", weekUsed: 99, resets: after(days: 1)),
        account("light", weekUsed: 10, resets: after(days: 3)),
    ]
}

@Test func usedUpWeeksFollowTheOthersInEveryOrder() {
    func names(_ sort: UsageSort) -> [String] {
        UsageOrder.sorted(mixedAccounts(), by: sort, now: now).map(\.name)
    }
    // Nothing is left of either used-up week, so the usage orders list the sooner reset first.
    #expect(names(.mostLeft) == ["undated", "light", "half", "full-soon", "full-late", "lost", "unread"])
    #expect(names(.leastLeft) == ["half", "light", "undated", "full-soon", "full-late", "lost", "unread"])
    // The reset orders sort each part by itself, a week with no reset time last in its part.
    #expect(names(.resetSoonest) == ["half", "light", "undated", "full-soon", "full-late", "lost", "unread"])
    #expect(names(.resetLatest) == ["light", "half", "undated", "full-late", "full-soon", "lost", "unread"])
}

@Test func leastLeftCountsAWeekWhoseResetPassedAsUnused() {
    let sorted = UsageOrder.sorted([
        account("stale", weekUsed: 100, resets: after(minutes: -5)),
        account("fresh", weekUsed: 5, resets: after(days: 2)),
    ], by: .leastLeft, now: now)
    #expect(sorted.map(\.name) == ["fresh", "stale"])
}

@Test func equalResetsGoByLabelInBothDirections() {
    let accounts = ["b", "a"].map { account($0, weekUsed: 20, resets: after(days: 1)) }
    #expect(UsageOrder.sorted(accounts, by: .resetSoonest, now: now).map(\.name) == ["a", "b"])
    #expect(UsageOrder.sorted(accounts, by: .resetLatest, now: now).map(\.name) == ["a", "b"])
}

@Test func mergeTakesFreshValuesAndStampsThem() {
    let merged = UsageMerge.merge(previous: nil, report: report([account("a", five: 31)], active: "a"))
    #expect(merged.active == "a")
    #expect(merged.fetchedAt == now)
    #expect(merged.lastError == nil)
    #expect(merged.accounts[0].fiveHour?.percent == 31)
    #expect(merged.accounts[0].fetchedAt == now)
}

@Test func mergeTakesAFreshLoginExpiry() {
    var previous = UsageFile.empty
    var old = account("a", five: 1)
    old.loginExpiresAt = after(days: 1)
    previous.accounts = [old]
    var fresh = account("a", five: 2)
    fresh.loginExpiresAt = after(days: 30)
    let merged = UsageMerge.merge(previous: previous, report: report([fresh], active: "a"))
    #expect(merged.accounts[0].loginExpiresAt == after(days: 30))
}

@Test func aFailedProbeKeepsTheKnownLoginExpiryWhenTheKeychainGaveNone() {
    var previous = UsageFile.empty
    var old = account("a", five: 44, fetchedAt: after(minutes: -10))
    old.loginExpiresAt = after(days: 2)
    previous.accounts = [old]
    let failed = account("a", .error)
    #expect(UsageMerge.merge(previous: previous, report: report([failed], active: "a")).accounts[0].loginExpiresAt
        == after(days: 2))
}

@Test func aLostLoginForgetsItsExpiry() {
    var lost = account("a", .loginRequired)
    lost.loginExpiresAt = after(minutes: -5)
    let merged = UsageMerge.merge(previous: nil, report: report([lost], active: "a"))
    #expect(merged.accounts[0].loginExpiresAt == nil)
}

@Test func mergeKeepsTheLastGoodValuesOfAFailedProbe() {
    let earlier = after(minutes: -10)
    var previous = UsageFile.empty
    previous.accounts = [account("a", five: 44, fetchedAt: earlier)]
    let failed = AccountUsage(name: "a", label: "A2", email: "a@x", status: .error, error: "timeout")

    let merged = UsageMerge.merge(previous: previous, report: report([failed]))

    let a = merged.accounts[0]
    #expect(a.status == .error)
    #expect(a.error == "timeout")
    #expect(a.label == "A2")
    #expect(a.fiveHour?.percent == 44)
    #expect(a.fetchedAt == earlier)
}

@Test func mergeOfAFailedProbeWithoutHistoryHasNoValues() {
    let failed = AccountUsage(name: "a", label: "a", email: nil, status: .error, error: "timeout")
    let merged = UsageMerge.merge(previous: .empty, report: report([failed]))
    #expect(merged.accounts[0].fiveHour == nil)
    #expect(merged.accounts[0].fetchedAt == nil)
}

@Test func mergeClearsALostLogin() {
    var previous = UsageFile.empty
    previous.accounts = [account("a", fetchedAt: after(minutes: -10))]
    let merged = UsageMerge.merge(previous: previous, report: report([account("a", .loginRequired)]))
    #expect(merged.accounts[0].fiveHour == nil)
    #expect(merged.accounts[0].fetchedAt == nil)
}

@Test func mergeDropsAccountsRemovedElsewhereAndClearsTheError() {
    var previous = UsageFile.empty
    previous.lastError = "old"
    previous.accounts = [account("gone"), account("a")]
    let merged = UsageMerge.merge(previous: previous, report: report([account("a")]))
    #expect(merged.accounts.map(\.name) == ["a"])
    #expect(merged.lastError == nil)
}

@Test func failedKeepsWhatWasShownAndSaysWhy() {
    var previous = UsageFile.empty
    previous.fetchedAt = after(minutes: -5)
    previous.accounts = [account("a")]
    let file = UsageMerge.failed(previous: previous, message: "dotsync를 찾을 수 없어요")
    #expect(file.accounts == previous.accounts)
    #expect(file.fetchedAt == previous.fetchedAt)
    #expect(file.lastError == "dotsync를 찾을 수 없어요")
    #expect(UsageMerge.failed(previous: nil, message: "x").accounts.isEmpty)
}

@Test func switchedMovesTheActiveAccount() {
    var file = UsageFile.empty
    file.active = "a"
    file.unsavedSeat = UnsavedSeat(email: "u@x", status: .ok)
    let switched = UsageMerge.switched(file, to: "b")
    #expect(switched.active == "b")
    #expect(switched.unsavedSeat == nil)
}

@Test func renamedAndRemovedEditOneAccount() {
    var file = UsageFile.empty
    file.accounts = [account("a"), account("b")]
    let renamed = UsageMerge.renamed(file, AccountInfo(name: "b", label: "밥", email: nil))
    #expect(renamed.accounts.map(\.label) == ["a", "밥"])
    #expect(UsageMerge.removed(file, "a").accounts.map(\.name) == ["b"])
}

@Test func refreshingMarksTheFileUntilTheRefreshEnds() {
    var file = UsageFile.empty
    file.active = "a"
    let marked = UsageMerge.refreshing(file, since: now)
    #expect(marked.refreshingSince == now)
    #expect(marked.active == "a")
    #expect(UsageMerge.merge(previous: marked, report: report([account("a")], active: "a")).refreshingSince == nil)
    #expect(UsageMerge.failed(previous: marked, message: "x").refreshingSince == nil)
}

@Test func liveMatchesActiveFollowsTheWeeklyReset() {
    let week = after(hours: 72)
    var file = UsageMerge.merge(previous: nil, report: report([account("a", week: week)], active: "a"))
    func live(_ reset: Date) -> LiveUsage {
        LiveUsage(updatedAt: now, fiveHour: nil, sevenDay: UsageWindow(percent: 50, resetsAt: reset))
    }
    #expect(UsageMerge.liveMatchesActive(file, live(week.addingTimeInterval(60))))
    #expect(!UsageMerge.liveMatchesActive(file, live(week.addingTimeInterval(61))))
    #expect(!UsageMerge.liveMatchesActive(file, nil))
    file.accounts[0].status = .error
    #expect(!UsageMerge.liveMatchesActive(file, live(week)))
}
