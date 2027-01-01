import Foundation
import Testing
@testable import DotsyncKit

private let t0 = Date(timeIntervalSince1970: 1_798_800_000)
private let on = AutoSwitchSettings(enabled: true, rule: .even, excluded: [])

private func minutes(_ count: Double) -> Date { t0.addingTimeInterval(count * 60) }

private func usage(_ percent: Int, fetched: Date?, status: AccountStatus = .ok) -> UsageFile {
    var file = UsageFile.empty
    file.active = "a"
    file.fetchedAt = fetched
    file.accounts = [AccountUsage(name: "a", label: "a", status: status,
                                  sevenDay: UsageWindow(percent: percent, resetsAt: minutes(5_000))),
                     AccountUsage(name: "b", label: "b", status: .ok,
                                  sevenDay: UsageWindow(percent: 0, resetsAt: minutes(5_000)))]
    return file
}

// MARK: when the checker reads Codex's usage

@Test func codexIsReadFiveMinutesAfterTheLastTimeIfItWorked() {
    let file = usage(40, fetched: minutes(-5))
    #expect(AutoSwitchRules.codexProbeIsDue(on, file: file, lastUse: minutes(-1), now: t0))
    #expect(!AutoSwitchRules.codexProbeIsDue(on, file: usage(40, fetched: minutes(-3)), lastUse: minutes(-1), now: t0))
    #expect(!AutoSwitchRules.codexProbeIsDue(.off, file: file, lastUse: minutes(-1), now: t0))
}

@Test func anIdleCodexIsLeftAlone() {
    let file = usage(40, fetched: minutes(-60))
    #expect(!AutoSwitchRules.codexProbeIsDue(on, file: file, lastUse: minutes(-70), now: t0))
    // The reading itself left the last trace.
    #expect(!AutoSwitchRules.codexProbeIsDue(on, file: file, lastUse: minutes(-60).addingTimeInterval(1), now: t0))
    // No trace to go by: better one reading too many.
    #expect(AutoSwitchRules.codexProbeIsDue(on, file: file, lastUse: nil, now: t0))
    // A switch still to make does not wait for more work.
    #expect(AutoSwitchRules.codexProbeIsDue(on, file: usage(98, fetched: minutes(-60)), lastUse: minutes(-70), now: t0))
}

@Test func aFailedReadingIsNotRepeatedAtOnce() {
    // Each try writes to the watched folder, which wakes the checker again.
    var tried = on
    tried.lastRefetchAt = minutes(-1)
    #expect(!AutoSwitchRules.codexProbeIsDue(tried, file: usage(40, fetched: nil), lastUse: t0, now: t0))
    tried.lastRefetchAt = minutes(-5)
    #expect(AutoSwitchRules.codexProbeIsDue(tried, file: usage(40, fetched: nil), lastUse: t0, now: t0))
}

@Test func codexIsNotReadInARest() {
    var resting = on
    resting.restUntil = minutes(1)
    #expect(!AutoSwitchRules.codexProbeIsDue(resting, file: usage(99, fetched: minutes(-20)), lastUse: t0, now: t0))
}

@Test func onlyAGoodReadingAtALimitAsksForASwitch() {
    #expect(AutoSwitchRules.codexNeedsSwitch(usage(98, fetched: t0), now: t0))
    #expect(!AutoSwitchRules.codexNeedsSwitch(usage(97, fetched: t0), now: t0))
    #expect(!AutoSwitchRules.codexNeedsSwitch(usage(98, fetched: t0, status: .error), now: t0))
    var failed = usage(98, fetched: t0)
    failed.lastError = "x"
    #expect(!AutoSwitchRules.codexNeedsSwitch(failed, now: t0))
}

@Test func codexsLastUseIsItsNewestLog() throws {
    let home = try temporaryDirectory()
    #expect(CodexActivity.lastUse(home: home) == nil)
    let codex = home.appendingPathComponent(".codex")
    try FileManager.default.createDirectory(at: codex, withIntermediateDirectories: true)
    for (name, at) in [("logs_2.sqlite", minutes(-9)), ("logs_2.sqlite-wal", minutes(-2)), ("auth.json", t0)] {
        let file = codex.appendingPathComponent(name)
        try Data("x".utf8).write(to: file)
        try FileManager.default.setAttributes([.modificationDate: at], ofItemAtPath: file.path)
    }
    #expect(CodexActivity.lastUse(home: home) == minutes(-2))
}

// MARK: the agent

@Test func theAgentAlsoRunsOnATimerForCodex() throws {
    let plist = AgentPlist(executable: URL(fileURLWithPath: "/A/dotsync"), watched: URL(fileURLWithPath: "/g"),
                           interval: AutoSwitchRules.codexCheckInterval)
    let raw = try PropertyListSerialization.propertyList(from: plist.data(), format: nil) as? [String: Any]
    #expect(raw?["StartInterval"] as? Int == 300)
    #expect(AgentPlist(data: try plist.data()) == plist)
    let claudeOnly = AgentPlist(executable: URL(fileURLWithPath: "/A/dotsync"), watched: URL(fileURLWithPath: "/g"))
    #expect(AutoSwitchAgent.action(enabled: true, installed: claudeOnly, wanted: plist) == .install)
}

// MARK: a run

private let report = """
{"fetched_at": "2027-01-01T10:00:00Z", "active": "a", "unsaved_seat": null, "accounts": [
 {"name": "a", "label": "a", "email": null, "status": "ok", "five_hour": null,
  "seven_day": {"percent": 99, "resets_at": "2030-01-01T00:00:00Z"}},
 {"name": "b", "label": "b", "email": null, "status": "ok", "five_hour": null,
  "seven_day": {"percent": 5, "resets_at": "2030-01-01T00:00:00Z"}}]}
"""

/// Codex answers during the first `busy` tries of `use`.
private func codexSwitch(busy: Int, patience: Duration = .seconds(20), stillOnOld: String = "[]")
    throws -> (AutoSwitchService, AutoSwitchStore, FakeDotsync) {
    let paths = try FakeDotsync(script: "")
    let usagePath = try paths.file("usage.json", report)
    let fake = try FakeDotsync(script: """
    if [ "$2" = usage ]; then cat '\(usagePath)'; exit 0; fi
    echo x >> "$0.tries"
    if [ $(wc -l < "$0.tries") -le \(busy) ]; then
      echo '{"error": {"code": "codex_busy", "message": "m"}}'; exit 1
    fi
    echo '{"name": "b", "label": "b", "email": null, "logged_in": true, "still_on_old": \(stillOnOld)}'
    """)
    let directory = try temporaryDirectory()
    let store = AutoSwitchStore(directory: directory, tool: .codex)
    try store.save(on)
    let cli = DotsyncCLI(executable: fake.executable, environment: ["PATH": "/usr/bin:/bin"], accountTool: .codex)
    let accounts = AccountService(cli: cli, store: UsageStore(directory: directory, tool: .codex))
    return (AutoSwitchService(accounts: accounts, store: store, gate: RefreshGate(), busyRetry: .milliseconds(20),
                              busyPatience: patience), store, fake)
}

private func tries(_ fake: FakeDotsync) -> Int { fake.calls().filter { $0[1] == "use" }.count }

@Test func aSwitchWaitsUntilCodexHasAnswered() async throws {
    let (service, store, fake) = try codexSwitch(busy: 2)
    let entry = await service.run(.switchNow, now: t0)
    #expect(entry?.result == .switched)
    #expect(entry?.to == "b")
    #expect(tries(fake) == 3)
    #expect(store.loadLog().count == 1)
    #expect(store.loadSettings().waitingSince == nil)
    #expect(store.settingsURL.lastPathComponent == "codex-auto-switch.json")
}

@Test func aSwitchThatNeverGetsItsTurnIsLeftToTheNextCheck() async throws {
    let (service, store, _) = try codexSwitch(busy: 1_000, patience: .milliseconds(100))
    #expect(await service.run(.switchNow, now: t0) == nil)
    #expect(store.loadLog().isEmpty)
    #expect(store.loadSettings().restUntil == nil)
    #expect(store.loadSettings().waitingSince == nil)
}

@Test func turningAutoSwitchOffEndsTheWait() async throws {
    let (service, store, fake) = try codexSwitch(busy: 1_000)
    let run = Task { await service.run(.switchNow, now: t0) }
    while store.loadSettings().waitingSince == nil { try await Task.sleep(for: .milliseconds(10)) }
    try store.updateSettings { $0.enabled = false }
    #expect(await run.value == nil)
    #expect(store.loadSettings() == AutoSwitchSettings(enabled: false, rule: .even, excluded: []))
    #expect(tries(fake) >= 1)
}

@Test func whatDidNotFollowIsInTheNotification() async throws {
    let (service, _, _) = try codexSwitch(busy: 0, stillOnOld: #"["chatgpt"]"#)
    let entry = try #require(await service.run(.switchNow, now: t0))
    let notice = try #require(AutoSwitchText.notification(for: entry, previous: nil, labels: [:], tool: .codex))
    #expect(notice.title == "GPT 자동 교체")
    #expect(notice.body.hasPrefix("a → b (주간 99%)\n"))
    #expect(notice.body.contains("ChatGPT 앱"))
}

// MARK: the menu

@Test func codexsStatusNeedsNoLiveUsageButTwoAccounts() {
    func status(_ settings: AutoSwitchSettings, _ file: UsageFile) -> String {
        AutoSwitchText.status(tool: .codex, settings: settings, agent: .on, file: file, live: nil, now: t0)
    }
    var one = usage(10, fetched: t0)
    one.accounts.removeLast()
    var waiting = on
    waiting.waitingSince = t0
    #expect(status(on, usage(10, fetched: t0)) == "켜져 있어요 · 지켜보는 중")
    #expect(status(on, one).hasPrefix("바꿀 계정이 없어요"))
    #expect(status(waiting, usage(99, fetched: t0)) == "바꿀 때가 됐어요 — Codex의 답변이 끝나면 바꿔요")
}
