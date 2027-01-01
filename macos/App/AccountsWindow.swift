import DotsyncKit
import SwiftUI

/// The 사용량 menu: the tool tabs, as in 세션, over the chosen tool's accounts.
struct UsageView: View {
    let claude: AccountsModel
    let codex: AccountsModel
    @Binding var tool: AccountTool

    var body: some View {
        // A new screen per tool: its scroll position and sheets are its own.
        AccountsWindow(model: tool == .claude ? claude : codex, tool: $tool).id(tool)
    }
}

/// "Claude | GPT": whose accounts 사용량 and 자동 교체 show.
struct AccountToolTabs: View {
    @Binding var tool: AccountTool

    var body: some View {
        ToolTabs(tool: $tool, claude: (.claude, AccountText.accountsName(.claude)),
                 codex: (.codex, AccountText.accountsName(.codex)))
    }
}

/// One tool's accounts, as the approved mockup "앱 A": the account in use on
/// top in a tinted glass card, the others in one glass list under column titles.
struct AccountsWindow: View {
    @Bindable var model: AccountsModel
    @Binding var tool: AccountTool

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { context in
            VStack(spacing: 0) {
                ContentHeader(title: "사용량") {
                    HStack(spacing: 12) {
                        AccountToolTabs(tool: $tool)
                        Spacer(minLength: 0)
                        // Why the rows have no "사용": auto switch alone switches.
                        if model.isAutoSwitchOn() {
                            Label(AutoSwitchText.onChip, systemImage: "arrow.triangle.2.circlepath")
                                .font(.system(size: 12, weight: .semibold)).foregroundStyle(.tint)
                                .padding(.horizontal, 12).frame(height: 34)
                                .background(GlassPanel(cornerRadius: 17))
                        }
                        HStack(spacing: 8) {
                            Text(model.running ?? "\(UsageText.ago(model.file.fetchedAt, now: context.date)) 갱신")
                                .font(.system(size: 12)).foregroundStyle(.secondary)
                            Button { Task { await model.refresh() } } label: {
                                Label("새로고침", systemImage: "arrow.clockwise")
                            }
                            .buttonStyle(PillButtonStyle())
                            .disabled(model.isBusy)
                        }
                        .padding(.leading, 12).padding(3)
                        .background(GlassPanel(cornerRadius: 17))
                        Button { model.sheet = .add(thenUse: nil) } label: {
                            Label("계정 추가", systemImage: "plus")
                        }
                        .buttonStyle(PillButtonStyle(prominent: true, height: 34))
                        .disabled(model.isBusy)
                    }
                }
                if let message = model.message {
                    MessageBar(text: message) { model.message = nil }
                        .padding(.horizontal, 18).padding(.top, 8)
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        if let active = model.file.activeAccount {
                            ActiveAccountCard(account: active, now: context.date, model: model)
                        } else if let seat = model.file.unsavedSeat {
                            UnsavedSeatCard(seat: seat, now: context.date, model: model)
                        }
                        let others = UsageOrder.sorted(model.file.accounts.filter { $0.name != model.file.active },
                                                       by: model.sort, now: context.date)
                        if !others.isEmpty {
                            let hasCard = model.file.activeAccount != nil || model.file.unsavedSeat != nil
                            ColumnHeader(title: "\(hasCard ? "다른 계정" : "계정") \(others.count)", showsLogin: model.tool.showsLoginExpiry,
                                         sort: $model.sort)
                            VStack(spacing: 0) {
                                ForEach(Array(others.enumerated()), id: \.element.id) { index, account in
                                    if index > 0 {
                                        Rectangle().fill(.primary.opacity(0.08)).frame(height: 1)
                                            .padding(.horizontal, 16)
                                    }
                                    AccountRow(account: account, now: context.date, model: model)
                                }
                            }
                            .padding(.vertical, 4)
                            .background(GlassPanel(cornerRadius: 18))
                        }
                        if model.file.accounts.isEmpty && model.file.unsavedSeat == nil {
                            Text("저장된 계정이 없어요 — ‘계정 추가’로 시작하세요")
                                .foregroundStyle(.secondary).padding(40)
                                .frame(maxWidth: .infinity)
                        }
                    }
                    .padding(.horizontal, 18).padding(.top, 8).padding(.bottom, 18)
                }
            }
            // Each redraw shows the account in use with Claude's latest numbers.
            .onChange(of: context.date) { if model.running == nil { model.reload() } }
        }
        .sheet(item: $model.sheet) { sheet in
            AccountSheet(sheet: sheet, model: model)
        }
        .confirmationDialog(
            "계정을 삭제할까요?",
            isPresented: Binding(get: { model.pendingRemoval != nil },
                                 set: { if !$0 { model.pendingRemoval = nil } }),
            presenting: model.pendingRemoval
        ) { account in
            Button("삭제", role: .destructive) { Task { await model.remove(account.name) } }
            Button("취소", role: .cancel) {}
        } message: { account in
            Text("이 맥에서 \(account.label)의 로그인이 지워져요.")
        }
    }
}

/// "다른 계정 6 · 주간 · 초기화 · 로그인" over the list, on the rows' columns,
/// with the sort button over their actions.
struct ColumnHeader: View {
    let title: String
    let showsLogin: Bool
    @Binding var sort: UsageSort

    var body: some View {
        HStack(spacing: AccountColumns.spacing) {
            Text(title).frame(width: AccountColumns.name, alignment: .leading)
            Text("주간").frame(maxWidth: .infinity, alignment: .leading)
            Text("초기화").frame(width: AccountColumns.reset, alignment: .leading)
            if showsLogin { Text("로그인").frame(width: AccountColumns.login, alignment: .leading) }
            SortMenu(sort: $sort)
                .frame(width: AccountColumns.actions, alignment: .trailing)
                // Taller than the titles, without moving the list down.
                .padding(.vertical, -6)
        }
        .font(.system(size: 11.5, weight: .semibold)).foregroundStyle(.secondary)
        .padding(.horizontal, 16)
    }
}

/// "많이 남은순 ⌄": the list's order, and the menu that changes it (approved
/// mockup "A. 드롭다운").
struct SortMenu: View {
    @Binding var sort: UsageSort

    var body: some View {
        Menu {
            Section("남은 사용량") {
                item("많이 남은순", .mostLeft)
                item("적게 남은순", .leastLeft)
            }
            Section("초기화 날짜") {
                item("빠른순", .resetSoonest)
                item("느린순", .resetLatest)
            }
        } label: {
            SortMenuLabel(title: UsageText.sortTitle(sort))
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel("정렬: \(UsageText.sortTitle(sort))")
    }

    /// A toggle is what a menu draws with a checkmark. Choosing the current
    /// order again keeps it.
    private func item(_ title: String, _ value: UsageSort) -> some View {
        Toggle(title, isOn: Binding(get: { sort == value }, set: { _ in sort = value }))
    }
}

struct SortMenuLabel: View {
    let title: String

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "arrow.up.arrow.down").font(.system(size: 9.5, weight: .semibold))
                .foregroundStyle(.secondary)
            Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.primary)
            Image(systemName: "chevron.down").font(.system(size: 8.5, weight: .bold))
                .foregroundStyle(.secondary)
        }
        .padding(.horizontal, 10).frame(height: 26)
        .background(GlassPanel(cornerRadius: 13, milk: 0.7, shadowRadius: 0))
        .contentShape(Capsule())
    }
}

/// The tool is on a login no saved account holds: the card says so and offers
/// to save it.
struct UnsavedSeatCard: View {
    let seat: UnsavedSeat
    let now: Date
    let model: AccountsModel

    var body: some View {
        HStack(spacing: 24) {
            VStack(alignment: .leading, spacing: 4) {
                BlueBadge(text: "사용 중 · 저장 안 됨", color: .orange)
                Text(seat.email ?? "알 수 없는 계정").font(.system(size: 18, weight: .bold))
                    .lineLimit(1).padding(.top, 4)
            }
            .frame(width: 190, alignment: .leading)
            RingMetricView(title: "주간", window: seat.sevenDay, now: now)
            ResetDateBlock(window: seat.sevenDay)
            if model.tool.showsLoginExpiry { LoginExpiryBlock(date: seat.loginExpiresAt, now: now) }
            Button("저장하기…") { model.askToSaveLoginInUse(thenUse: nil) }
                .buttonStyle(PillButtonStyle(prominent: true))
                .disabled(model.isBusy)
        }
        .padding(.horizontal, 20).padding(.vertical, 18)
        .background(GlassPanel(cornerRadius: 20, tint: .blue))
    }
}
