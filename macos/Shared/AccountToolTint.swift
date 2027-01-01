import DotsyncKit
import SwiftUI

extension AccountTool {
    /// The tool's color wherever Claude and GPT stand side by side: the
    /// window's tabs and the "지금 사용 중" widget.
    var tint: Color {
        switch self {
        case .claude: Color(red: 0x1f / 255, green: 0x6f / 255, blue: 0xe0 / 255)
        case .codex: Color(red: 0xd9 / 255, green: 0x70 / 255, blue: 0)
        }
    }
}
