import DotsyncKit
import SwiftUI

/// The one dotsync window: the rail, and the chosen menu beside it. The title
/// bar is hidden so the rail runs the window's full height (mockup `D-usage`).
struct RootView: View {
    let accounts: AccountsModel
    let codexAccounts: AccountsModel
    let settings: SettingsModel
    let sessions: SessionsModel
    let autoSwitch: AutoSwitchModel
    let codexAutoSwitch: AutoSwitchModel
    /// Quitting that waits here for long work to end.
    let quitting: AppDelegate
    /// Remembered across launches.
    @AppStorage("rail") private var selection: RailItem = .usage
    /// The tab of 사용량 and 자동 교체: the two are about the same accounts.
    @AppStorage("usageTab") private var accountTool: AccountTool = .claude
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        HStack(spacing: 0) {
            Rail(selection: $selection, badges: [.settings: settings.badge])
            VStack(spacing: 0) {
                // "정리가 끝나면 꺼져요" and the progress; ✕ keeps dotsync open.
                if let notice = quitting.quitNotice {
                    MessageBar(text: notice) { quitting.keepOpen() }
                        .padding(EdgeInsets(top: 14, leading: 20, bottom: 0, trailing: 18))
                }
                Group {
                    switch selection {
                    case .usage: UsageView(claude: accounts, codex: codexAccounts, tool: $accountTool)
                    case .settings: SettingsView(model: settings, codexSessionWork: sessions[.codex].work != nil)
                    case .sessions: SessionsView(model: sessions)
                    case .autoSwitch:
                        AutoSwitchView(model: accountTool == .claude ? autoSwitch : codexAutoSwitch,
                                       accounts: accountTool == .claude ? accounts : codexAccounts, tool: $accountTool)
                            .id(accountTool)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .ignoresSafeArea(.container, edges: .top)
        .frame(minWidth: 1080, minHeight: 640)
        // Looks the same focused or not: macOS would dim what follows the
        // window's state in a window that isn't in front.
        .environment(\.appearsActive, true)
        // The desktop shows through, behind the glass panels.
        .containerBackground(for: .window) { WindowBackdrop() }
        // The auto-switch checker's link works unseen; every other dotsync://
        // link comes from a usage widget.
        .onOpenURL { url in
            let link = AppLink(url: url)
            if case .autoSwitch(let request, let tool)? = link {
                Task { await (tool == .claude ? autoSwitch : codexAutoSwitch).handle(request) }
                return
            }
            selection = .usage
            if let tool = link?.tool { accountTool = tool }
            (accountTool == .claude ? accounts : codexAccounts).handle(url)
        }
        // Once per window, not on every return to 사용량.
        .task { await accounts.refresh() }
        .task { await codexAccounts.refresh() }
        .onAppear { quitting.showWindow = { openWindow(id: "main") } }
    }
}

/// A menu's title row, as in the mockups: 52 pt high, the title in 15 pt
/// bold, the menu's controls on the right.
struct ContentHeader<Trailing: View>: View {
    let title: String
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(spacing: 12) {
            Text(title).font(.system(size: 15, weight: .bold))
            trailing.frame(maxWidth: .infinity, alignment: .trailing)
        }
        .padding(EdgeInsets(top: 14, leading: 20, bottom: 4, trailing: 18))
        .frame(height: 52)
    }
}
