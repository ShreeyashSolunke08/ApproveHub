let html5QrCode = null;
let currentFacingMode = "environment";

function parseApprovalCodeFromQr(qrData) {
    if (!qrData) return null;
    qrData = qrData.trim();
    if (qrData.includes("/verify/")) {
        const parts = qrData.split("/verify/");
        if (parts.length > 1) {
            return parts[1].split("?")[0].split("#")[0].trim();
        }
    }
    if (qrData.startsWith("AH-") || qrData.includes("-IT-") || qrData.includes("-COMP-") || qrData.length >= 8) {
        return qrData.split(" ")[0].trim();
    }
    return qrData;
}

function onScanSuccess(decodedText) {
    if (html5QrCode) {
        html5QrCode.stop().catch(() => {});
    }
    const successBox = document.getElementById("verifySuccessBox");
    if (successBox) successBox.style.display = "block";

    const code = parseApprovalCodeFromQr(decodedText);
    if (code) {
        setTimeout(() => {
            window.location.href = "/verify/" + encodeURIComponent(code);
        }, 500);
    } else {
        alert("Scanned QR code content: " + decodedText);
    }
}

function initScannerInstance() {
    html5QrCode = new Html5Qrcode("reader");
    const config = { fps: 15, qrbox: { width: 230, height: 230 }, aspectRatio: 1.0 };

    html5QrCode.start(
        { facingMode: currentFacingMode },
        config,
        onScanSuccess
    ).then(() => {
        document.getElementById("statusText").textContent = "Camera active. Align QR badge in viewfinder.";
    }).catch(() => {
        document.getElementById("statusText").innerHTML = "<span style='color:#BE123C;'>Camera access unavailable. Use Upload Image tab or check browser permissions.</span>";
    });
}

function startCameraScanner() {
    const readerElement = document.getElementById("reader");
    if (!readerElement) return;

    if (html5QrCode) {
        html5QrCode.stop().catch(() => {}).then(() => {
            initScannerInstance();
        });
    } else {
        initScannerInstance();
    }
}

function restartScanner() {
    currentFacingMode = (currentFacingMode === "environment") ? "user" : "environment";
    startCameraScanner();
}

function switchScanMode(mode) {
    const camSection = document.getElementById("cameraScanSection");
    const upSection = document.getElementById("uploadScanSection");
    const camBtn = document.getElementById("tabCameraBtn");
    const upBtn = document.getElementById("tabUploadBtn");

    if (mode === "camera") {
        camSection.style.display = "block";
        upSection.style.display = "none";
        camBtn.className = "btn";
        camBtn.style.background = "";
        upBtn.className = "btn secondary";
        upBtn.style.background = "transparent";
        startCameraScanner();
    } else {
        if (html5QrCode) {
            html5QrCode.stop().catch(() => {});
        }
        camSection.style.display = "none";
        upSection.style.display = "block";
        upBtn.className = "btn";
        upBtn.style.background = "";
        camBtn.className = "btn secondary";
        camBtn.style.background = "transparent";
    }
}

function handleQrFileUpload(e) {
    const file = e.target.files[0];
    if (!file) return;

    const status = document.getElementById("uploadResultStatus");
    status.textContent = "Scanning document image...";

    const fileScanner = new Html5Qrcode("reader");
    fileScanner.scanFile(file, true)
        .then(decodedText => {
            status.innerHTML = `<span style='color:#059669;font-weight:700;'>✓ QR Code found! Redirecting...</span>`;
            onScanSuccess(decodedText);
        })
        .catch(() => {
            status.innerHTML = `<span style='color:#BE123C;'>Could not detect a valid QR code in this image. Please try a clearer photo or enter the code manually.</span>`;
        });
}

window.addEventListener("DOMContentLoaded", () => {
    const input = document.getElementById("qrFileInput");
    if (input) input.addEventListener("change", handleQrFileUpload);
    startCameraScanner();
});
