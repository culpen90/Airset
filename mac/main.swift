import AppKit
import WebKit
import UniformTypeIdentifiers

/// Serves the bundled interface. Only regular files under the resources directory can be requested.
final class BundleAssets: NSObject, WKURLSchemeHandler {
    static let scheme = "airset-asset"
    static let base = "airset-asset://bundle/"
    let directory: URL

    init(directory: URL) {
        self.directory = directory.resolvingSymlinksInPath().standardizedFileURL
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "bundle" else {
            task.didFailWithError(URLError(.unsupportedURL))
            return
        }
        let file = directory.appendingPathComponent(url.path).standardizedFileURL.resolvingSymlinksInPath()
        guard file.path.hasPrefix(directory.path + "/"),
              let data = try? Data(contentsOf: file, options: .mappedIfSafe) else {
            task.didFailWithError(URLError(.fileDoesNotExist))
            return
        }
        let mime: String
        switch file.pathExtension {
        case "js": mime = "text/javascript"
        case "css": mime = "text/css"
        default: mime = UTType(filenameExtension: file.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
        }
        task.didReceive(URLResponse(url: url, mimeType: mime, expectedContentLength: data.count, textEncodingName: nil))
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}

@MainActor
final class Application: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private lazy var resolver = AudioResolver(identity: origin.host!)
    private var providerSheet: ProviderSheet?
    private let origin = URL(string: "https://" + Bundle.main.bundleIdentifier! + "/")!

    func applicationDidFinishLaunching(_ notification: Notification) {
        configureMenus()
        let config = WKWebViewConfiguration()
        resolver.install(in: config.userContentController)
        config.mediaTypesRequiringUserActionForPlayback = []
        config.preferences.isElementFullscreenEnabled = true
        let files = Bundle.main.resourceURL!.appendingPathComponent("web")
        config.setURLSchemeHandler(BundleAssets(directory: files), forURLScheme: BundleAssets.scheme)
        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1180, height: 790),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.title = "Airset"
        window.minSize = NSSize(width: 540, height: 490)
        window.titlebarSeparatorStyle = .none
        window.appearance = NSAppearance(named: .aqua)
        window.titlebarAppearsTransparent = true
        window.backgroundColor = NSColor(srgbRed: 0.973, green: 0.969, blue: 0.957, alpha: 1)
        window.contentView = webView
        window.center()
        window.setFrameAutosaveName("AirsetLibraryWindow")
        showLibrary()
        loadLibrary()
    }

    private func loadLibrary() {
        do {
            let index = Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "web")!
            let html = try String(contentsOf: index, encoding: .utf8)
            // The document's HTTPS origin supplies the provider referrer and owns localStorage.
            // The base element resolves packaged scripts, artwork and styles within the app.
            let page = html.replacingOccurrences(of: "<head>", with: "<head><base href=\"\(BundleAssets.base)\">",
                                                 options: .caseInsensitive)
            webView.loadHTMLString(page, baseURL: origin)
        } catch {
            let alert = NSAlert(error: error)
            alert.runModal()
        }
    }

    @objc private func showLibrary() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func focusSearch() {
        showLibrary()
        window.makeFirstResponder(webView)
        webView.evaluateJavaScript("window.airsetFocusSearch?.()")
    }

    private func configureMenus() {
        let bar = NSMenu()
        let app = NSMenu(title: "Airset")
        app.addItem(withTitle: "About Airset", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Hide Airset", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Quit Airset", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        let file = NSMenu(title: "File")
        file.addItem(withTitle: "Search or Open a Link…", action: #selector(focusSearch), keyEquivalent: "l").target = self
        file.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")

        let edit = NSMenu(title: "Edit")
        for (title, action, key) in [("Undo", "undo:", "z"), ("Redo", "redo:", "Z"),
                                     ("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"),
                                     ("Select All", "selectAll:", "a")] {
            edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }

        let windows = NSMenu(title: "Window")
        windows.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        let fullScreen = windows.addItem(withTitle: "Toggle Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        fullScreen.keyEquivalentModifierMask = [.control, .command]
        NSApp.windowsMenu = windows

        for menu in [app, file, edit, windows] {
            let item = NSMenuItem()
            item.submenu = menu
            bar.addItem(item)
        }
        NSApp.mainMenu = bar
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    private func openLink(_ url: URL?, fromLibrary: Bool) {
        guard let url, url.scheme?.lowercased() == "https",
              let host = url.host?.lowercased(), url.user == nil, url.password == nil,
              url.port == nil || url.port == 443 else { return }
        let domains = ["youtube.com", "youtu.be", "youtube-nocookie.com", "vimeo.com", "dailymotion.com", "dai.ly"]
        guard fromLibrary || domains.contains(where: { host == $0 || host.hasSuffix("." + $0) }) else { return }
        if ["www.dailymotion.com", "dailymotion.com", "dai.ly", "www.vimeo.com", "vimeo.com", "player.vimeo.com"].contains(host) {
            providerSheet?.dismiss()
            let sheet = ProviderSheet(url: url) { [weak self] link in
                self?.webView.callAsyncJavaScript("window.airsetImportLink?.(link)", arguments: ["link": link],
                                                  in: nil, in: .page, completionHandler: nil)
            }
            providerSheet = sheet
            sheet.present(in: window)
        } else {
            NSWorkspace.shared.open(url)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
        guard let target = action.targetFrame else {
            if action.navigationType == .linkActivated { openLink(action.request.url, fromLibrary: action.sourceFrame.isMainFrame) }
            decisionHandler(.cancel)
            return
        }
        if target.isMainFrame, let url = action.request.url, url != origin, url.absoluteString != "about:blank" {
            if action.navigationType == .linkActivated { openLink(url, fromLibrary: action.sourceFrame.isMainFrame) }
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func applicationWillTerminate(_ notification: Notification) { resolver.cancel() }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { loadLibrary() }
}

let app = NSApplication.shared
let application = Application()
app.setActivationPolicy(.regular)
app.delegate = application
app.run()
