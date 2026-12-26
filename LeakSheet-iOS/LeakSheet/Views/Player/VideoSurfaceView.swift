import AVFoundation
import AVKit
import SwiftUI

#if os(macOS)

struct VideoSurfaceView: NSViewRepresentable {
    let player: AVPlayer?

    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.showsFullScreenToggleButton = true
        view.updatesNowPlayingInfoCenter = false
        return view
    }

    func updateNSView(_ view: AVPlayerView, context: Context) {
        if view.player !== player { view.player = player }
    }
}

struct NativeFullScreenVideoPresenter: View {
    let player: AVPlayer?
    @Binding var isPresented: Bool

    var body: some View { EmptyView() }
}

#else

struct VideoSurfaceView: UIViewRepresentable {
    let player: AVPlayer?

    final class PlayerLayerView: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }
        var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }  // swiftlint:disable:this force_cast
    }

    func makeUIView(context: Context) -> PlayerLayerView {
        let view = PlayerLayerView()
        view.playerLayer.videoGravity = .resizeAspect
        view.playerLayer.player = player
        view.backgroundColor = .black
        return view
    }

    func updateUIView(_ view: PlayerLayerView, context: Context) {
        view.playerLayer.player = player
    }
}

struct NativeFullScreenVideoPresenter: UIViewControllerRepresentable {
    let player: AVPlayer?
    @Binding var isPresented: Bool

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIViewController(context: Context) -> UIViewController {
        UIViewController()
    }

    func updateUIViewController(_ host: UIViewController, context: Context) {
        if isPresented, context.coordinator.playerController == nil {
            let controller = DismissReportingPlayerViewController()
            controller.player = player
            controller.showsPlaybackControls = true
            controller.videoGravity = .resizeAspect
            controller.onDismiss = { [weak coordinator = context.coordinator] in
                coordinator?.playerController = nil
                isPresented = false
            }
            context.coordinator.playerController = controller
            host.present(controller, animated: true)
        } else if !isPresented, let controller = context.coordinator.playerController {
            context.coordinator.playerController = nil
            controller.presentingViewController?.dismiss(animated: true)
        }
    }

    final class Coordinator {
        var playerController: DismissReportingPlayerViewController?
    }

    static func dismantleUIViewController(_ host: UIViewController, coordinator: Coordinator) {
        if let controller = coordinator.playerController {
            coordinator.playerController = nil
            controller.onDismiss = nil
            controller.presentingViewController?.dismiss(animated: true)
        }
    }
}

final class DismissReportingPlayerViewController: AVPlayerViewController {
    var onDismiss: (() -> Void)?

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        if isBeingDismissed || presentingViewController == nil {
            onDismiss?()
        }
    }
}

#endif
