import AppKit
import WebKit

/// An isolated provider browser with navigation and one-click import of a selected video.
@MainActor
final class ProviderSheet: NSObject, WKNavigationDelegate {
    let panel: NSPanel
    let browser: WKWebView
    private let initialURL: URL
    private let hostDomain: String
    private let onImport: (String) -> Void
    private let back = NSButton()
    private let add = NSButton()
    private var observations: [NSKeyValueObservation] = []

    init(url: URL, onImport: @escaping (String) -> Void) {
        initialURL = url
        self.onImport = onImport
        let vimeo = url.host?.hasSuffix("vimeo.com") == true
        let name = vimeo ? "Vimeo" : "Dailymotion"
        hostDomain = vimeo ? "vimeo.com" : "dailymotion.com"
        let config = WKWebViewConfiguration()
        config.preferences.isElementFullscreenEnabled = true
        browser = WKWebView(frame: .zero, configuration: config)
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 890, height: 620),
                        styleMask: [.titled, .resizable], backing: .buffered, defer: false)
        super.init()
        panel.isReleasedWhenClosed = false
        panel.title = name
        browser.navigationDelegate = self

        let close = NSButton(title: "Done", target: self, action: #selector(dismiss))
        close.keyEquivalent = "\u{1B}"
        let title = NSTextField(labelWithString: name)
        title.font = .systemFont(ofSize: 14, weight: .semibold)
        back.title = "Back"
        back.bezelStyle = .rounded
        back.target = browser
        back.action = #selector(WKWebView.goBack(_:))
        add.title = "Add to Airset"
        add.bezelStyle = .rounded
        add.target = self
        add.action = #selector(addVideo)
        let toolbar = NSStackView(views: [back, title, NSView(), add, close])
        toolbar.edgeInsets = NSEdgeInsets(top: 6, left: 14, bottom: 6, right: 14)
        let content = NSView()
        panel.contentView = content
        for view in [toolbar, browser] as [NSView] {
            view.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(view)
        }
        NSLayoutConstraint.activate([
            toolbar.topAnchor.constraint(equalTo: content.topAnchor),
            toolbar.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            toolbar.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            browser.topAnchor.constraint(equalTo: toolbar.bottomAnchor),
            browser.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            browser.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            browser.bottomAnchor.constraint(equalTo: content.bottomAnchor)
        ])
        observations = [
            browser.observe(\.url, options: [.initial, .new]) { [weak self] _, _ in
                Task { @MainActor in self?.updateControls() }
            },
            browser.observe(\.canGoBack, options: [.new]) { [weak self] _, _ in
                Task { @MainActor in self?.updateControls() }
            }
        ]
    }

    func present(in parent: NSWindow) {
        panel.setContentSize(NSSize(width: min(890, parent.frame.width - 40),
                                    height: min(620, parent.frame.height - 85)))
        parent.beginSheet(panel)
        browser.load(URLRequest(url: initialURL))
    }

    private func updateControls() {
        back.isEnabled = browser.canGoBack
        add.isEnabled = browser.url.flatMap { AudioResolver.canonicalURL($0.absoluteString) } != nil
    }

    @objc private func addVideo() {
        guard let url = browser.url?.absoluteString, let link = AudioResolver.canonicalURL(url) else { return }
        dismiss()
        onImport(link)
    }

    @objc func dismiss() {
        panel.sheetParent?.endSheet(panel)
        browser.stopLoading()
        browser.loadHTMLString("", baseURL: nil)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
        guard action.targetFrame?.isMainFrame != false, let target = action.request.url,
              target.absoluteString != "about:blank" else { decisionHandler(.allow); return }
        let host = target.host?.lowercased() ?? ""
        let sameProvider = host == hostDomain || host.hasSuffix("." + hostDomain)
        let shortLink = hostDomain == "dailymotion.com" && host == "dai.ly"
        guard target.scheme == "https", sameProvider || shortLink else { decisionHandler(.cancel); return }
        if action.targetFrame == nil {
            browser.load(action.request)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }
}
