import DotsyncKit
import SwiftUI
import WidgetKit

struct UsageEntry: TimelineEntry {
    let date: Date
    /// Whose accounts `file` holds.
    var tool = AccountTool.claude
    let file: UsageFile
    /// Codex's accounts, for "지금 사용 중", which shows both tools.
    var codex = UsageFile.empty
    /// Claude's status line as read with `file`: the in-use widget's header
    /// says when it reported, and its ↻ only reads it again.
    var live: LiveUsage?
    /// No "사용" buttons while it is on (spec 5.8).
    var autoSwitchOn = false
    /// The list's order; the app redraws the widget when another is chosen.
    var sort = UsageSort.mostLeft
}

/// Reads the usage file once and adds an entry only where the widget changes;
/// remaining times are live texts that count down by themselves.
struct UsageProvider: TimelineProvider {
    enum Content {
        /// Claude's account in use, and the others.
        case accounts
        /// Both tools' accounts in use.
        case inUse
        /// One tool's other accounts.
        case list(AccountTool)
    }

    let content: Content

    private var tool: AccountTool {
        if case .list(let tool) = content { tool } else { .claude }
    }

    /// The widget shows the account in use, whose numbers Claude's status
    /// line moves on between refreshes.
    private var showsInUse: Bool {
        if case .list = content { false } else { true }
    }

    func placeholder(in context: Context) -> UsageEntry {
        UsageEntry(date: .now, file: .empty)
    }

    func getSnapshot(in context: Context, completion: @escaping (UsageEntry) -> Void) {
        completion(entry(at: .now))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<UsageEntry>) -> Void) {
        let first = entry(at: .now)
        let entries = WidgetLayout.timelineDates(for: [first.file, first.codex], now: first.date).map { date in
            UsageEntry(date: date, tool: first.tool, file: first.file, codex: first.codex, live: first.live,
                       autoSwitchOn: first.autoSwitchOn, sort: first.sort)
        }
        let next = WidgetLayout.nextReload(after: first.date, showsInUse: showsInUse, file: first.file)
        completion(Timeline(entries: entries, policy: .after(next)))
    }

    private func entry(at date: Date) -> UsageEntry {
        let (file, live) = load()
        var codex = UsageFile.empty
        if case .inUse = content { codex = UsageStore.shared(.codex)?.load() ?? .empty }
        return UsageEntry(date: date, tool: tool, file: file, codex: codex, live: live, autoSwitchOn: autoSwitchOn(),
                          sort: UsageStore.shared(tool)?.loadSort() ?? .mostLeft)
    }

    /// The tool's auto-switch.json beside usage.json; the app redraws the widget when it
    /// turns auto switch on or off.
    private func autoSwitchOn() -> Bool {
        AutoSwitchStore.shared(tool)?.loadSettings().enabled ?? false
    }

    /// The tool's usage file, with the active account's numbers from Claude's status line
    /// when those are newer, and that status line. Read only when WidgetKit
    /// asks for a timeline, not each time the widget comes on screen.
    private func load() -> (file: UsageFile, live: LiveUsage?) {
        guard let store = UsageStore.shared(tool) else { return (.empty, nil) }
        let live = store.loadLive()
        return (UsageMerge.withLive(store.load() ?? .empty, live), live)
    }
}

@main
struct DotsyncWidgets: WidgetBundle {
    var body: some Widget {
        AccountsWidget()
        InUseWidget()
        AccountListWidget()
        CodexAccountListWidget()
        SystemStatsWidget()
    }
}

/// The in-use card and the list together.
struct AccountsWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "dotsync.accounts", provider: UsageProvider(content: .accounts)) { entry in
            AccountsWidgetView(entry: entry)
        }
        .configurationDisplayName("Claude 계정")
        .description("Claude Code 계정별 사용량을 보고 계정을 바꿔요.")
        .supportedFamilies([.systemLarge, .systemExtraLarge])
        .contentMarginsDisabled()
    }
}

/// The accounts in use alone, Claude's and GPT's — over the account lists in
/// Notification Center, they read as one tall widget.
struct InUseWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "dotsync.inuse", provider: UsageProvider(content: .inUse)) { entry in
            InUseWidgetView(entry: entry)
        }
        .configurationDisplayName("지금 사용 중")
        .description("Claude와 GPT가 지금 쓰는 계정의 사용량을 함께 보여줘요.")
        .supportedFamilies([.systemMedium])
        .contentMarginsDisabled()
    }
}

/// The other accounts alone, up to seven.
struct AccountListWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "dotsync.list", provider: UsageProvider(content: .list(.claude))) { entry in
            AccountListWidgetView(entry: entry)
        }
        .configurationDisplayName("Claude 계정 목록")
        .description("Claude의 다른 계정들의 사용량을 보고 계정을 바꿔요.")
        .supportedFamilies([.systemLarge])
        .contentMarginsDisabled()
    }
}

/// The same list of the ChatGPT accounts Codex uses. People have few of them,
/// so it also comes in medium.
struct CodexAccountListWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "dotsync.codex-list", provider: UsageProvider(content: .list(.codex))) { entry in
            AccountListWidgetView(entry: entry)
        }
        .configurationDisplayName("GPT 계정 목록")
        .description("GPT의 다른 계정들의 사용량을 보고 계정을 바꿔요.")
        .supportedFamilies([.systemMedium, .systemLarge])
        .contentMarginsDisabled()
    }
}
