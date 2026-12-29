import MapKit
import SwiftUI

/// The places from one answer as numbered pins, plus her own position if she has allowed location.
struct PlacesMapView: View {
    let places: [Place]
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var selected: String?

    private var pinned: [(Int, Place, CLLocationCoordinate2D)] {
        places.enumerated().compactMap { i, p in
            guard let lat = p.lat, let lon = p.lon else { return nil }
            return (i + 1, p, CLLocationCoordinate2D(latitude: lat, longitude: lon))
        }
    }

    var body: some View {
        NavigationStack {
            Map(initialPosition: .automatic, selection: $selected) {
                ForEach(pinned, id: \.1.name) { n, p, c in
                    Marker(p.name, monogram: Text("\(n)"), coordinate: c).tint(.red).tag(p.name)
                }
                UserAnnotation()
            }
            .mapControls { MapUserLocationButton(); MapCompass(); MapScaleView() }
            .safeAreaInset(edge: .bottom) {
                if let name = selected, let p = places.first(where: { $0.name == name }) {
                    Button { if let u = URL(string: p.maps) { openURL(u) } } label: {
                        Label("Open \(p.name) in Maps", systemImage: "arrow.triangle.turn.up.right.diamond")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent).padding()
                }
            }
            .navigationTitle("Map / 地図")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}
