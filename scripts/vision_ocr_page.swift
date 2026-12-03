// Read all the text on a page (receipt, form, photo) with Apple's Vision framework.
//
// Usage:
//   swift scripts/vision_ocr_page.swift [--no-correction] image1.jpg image2.jpg ...
//
// Prints one JSON object per image:
//   {"path": "...", "width": 1500, "height": 2000,
//    "lines": [{"text": "...", "confidence": 0.98, "box": [x, y, w, h], "angle": -2.1}, ...]}
// "box" is the text's position as fractions of the image size, measured from
// the TOP-LEFT corner (Vision itself measures from the bottom-left; we flip it).
// "angle" is the slant of the text line in degrees (positive = rising to the right).
// Turning the pieces into rows of text is left to the caller (see ocr_receipts.py).

import Foundation
import ImageIO
import Vision

var useCorrection = true
var paths: [String] = []
for arg in CommandLine.arguments.dropFirst() {
    if arg == "--no-correction" { useCorrection = false } else { paths.append(arg) }
}

func emit(_ object: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    print(String(data: data, encoding: .utf8)!)
}

func round3(_ v: CGFloat) -> Double { (Double(v) * 1000).rounded() / 1000 }

for path in paths {
    let url = URL(fileURLWithPath: path) as CFURL
    guard let source = CGImageSourceCreateWithURL(url, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        emit(["path": path, "lines": [], "error": "could not load image"])
        continue
    }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = useCorrection
    request.recognitionLanguages = ["en-US"]

    do {
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    } catch {
        emit(["path": path, "lines": [], "error": "\(error)"])
        continue
    }

    var lines: [[String: Any]] = []
    for obs in request.results ?? [] {
        guard let top = obs.topCandidates(1).first else { continue }
        let b = obs.boundingBox
        let w = CGFloat(image.width), h = CGFloat(image.height)
        let dx = (obs.topRight.x - obs.topLeft.x) * w, dy = (obs.topRight.y - obs.topLeft.y) * h
        let angle = (Double(atan2(dy, dx)) * 180 / Double.pi * 10).rounded() / 10
        lines.append([
            "text": top.string,
            "confidence": (Double(top.confidence) * 100).rounded() / 100,
            "box": [round3(b.minX), round3(1 - b.maxY), round3(b.width), round3(b.height)],
            "angle": angle,
        ])
    }
    emit(["path": path, "width": image.width, "height": image.height, "lines": lines])
}
