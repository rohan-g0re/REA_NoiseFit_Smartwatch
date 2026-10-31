import Foundation
import UIKit

enum DialRenderer {
    static let size = CGSize(width: 466, height: 466)
    static let defaultAccent = UIColor(red: 0.95, green: 0.38, blue: 0.22, alpha: 1)

    /// Contract entry point: always returns Data (empty if PNG encoding failed).
    static func renderPNG(snapshot: UsageSnapshot, accent: UIColor = DialRenderer.defaultAccent) -> Data {
        render(snapshot: snapshot, accent: accent) ?? Data()
    }

    static func render(snapshot: UsageSnapshot, accent: UIColor = DialRenderer.defaultAccent) -> Data? {
        // Scale 1 so the PNG is exactly 466x466 pixels (the default format uses the screen scale).
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let renderer = UIGraphicsImageRenderer(size: size, format: format)
        let image = renderer.image { context in
            UIColor(red: 0.04, green: 0.04, blue: 0.06, alpha: 1).setFill()
            context.fill(CGRect(origin: .zero, size: size))

            let inset: CGFloat = 34
            let ringRect = CGRect(x: inset, y: inset, width: size.width - inset * 2, height: size.height - inset * 2)
            accent.setStroke()
            let ring = UIBezierPath(ovalIn: ringRect)
            ring.lineWidth = 8
            ring.stroke()

            draw(snapshot.dayLabel, in: CGRect(x: 0, y: 116, width: size.width, height: 30), font: .systemFont(ofSize: 22, weight: .semibold), color: .lightGray)
            draw(snapshot.tokens, in: CGRect(x: 0, y: 165, width: size.width, height: 86), font: .systemFont(ofSize: 68, weight: .bold), color: .white)
            draw("\(snapshot.sessions) SESSIONS", in: CGRect(x: 0, y: 270, width: size.width, height: 34), font: .systemFont(ofSize: 22, weight: .medium), color: .lightGray)
            draw(snapshot.change, in: CGRect(x: 0, y: 326, width: size.width, height: 42), font: .systemFont(ofSize: 30, weight: .bold), color: .systemGreen)
            draw("CLAUDEWRIST", in: CGRect(x: 0, y: 407, width: size.width, height: 24), font: .systemFont(ofSize: 15, weight: .semibold), color: .gray)
        }
        return image.pngData()
    }

    private static func draw(_ text: String, in rect: CGRect, font: UIFont, color: UIColor) {
        let attributes: [NSAttributedString.Key: Any] = [
            .font: font,
            .foregroundColor: color,
            .paragraphStyle: centeredParagraphStyle
        ]
        text.draw(in: rect, withAttributes: attributes)
    }

    private static var centeredParagraphStyle: NSParagraphStyle {
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        return style
    }
}
