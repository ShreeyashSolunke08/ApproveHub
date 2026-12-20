let canvas, ctx;
let isDrawing = false;
let hasDrawn = false;
let currentColor = "#0F172A";
let currentWidth = 2.8;
let lastX = 0;
let lastY = 0;
let pollTimer = null;

function initSignatureCanvas() {
    canvas = document.getElementById("signatureCanvas");
    if (!canvas) return;
    ctx = canvas.getContext("2d");

    const ratio = Math.max(window.devicePixelRatio || 2, 2);
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * ratio;
    canvas.height = rect.height * ratio;
    ctx.scale(ratio, ratio);

    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = currentColor;
    ctx.lineWidth = currentWidth;

    canvas.addEventListener("mousedown", startDrawing);
    canvas.addEventListener("mousemove", draw);
    window.addEventListener("mouseup", stopDrawing);

    canvas.addEventListener("touchstart", function(e) {
        e.preventDefault();
        const touch = e.touches[0];
        const r = canvas.getBoundingClientRect();
        startDrawing({ offsetX: touch.clientX - r.left, offsetY: touch.clientY - r.top });
    }, { passive: false });

    canvas.addEventListener("touchmove", function(e) {
        e.preventDefault();
        const touch = e.touches[0];
        const r = canvas.getBoundingClientRect();
        draw({ offsetX: touch.clientX - r.left, offsetY: touch.clientY - r.top });
    }, { passive: false });

    window.addEventListener("touchend", stopDrawing);

    document.querySelectorAll(".color-btn").forEach(btn => {
        btn.addEventListener("click", function() {
            document.querySelectorAll(".color-btn").forEach(b => {
                b.classList.remove("active");
                b.style.boxShadow = "0 0 0 1px var(--bd)";
            });
            this.classList.add("active");
            currentColor = this.getAttribute("data-color");
            this.style.boxShadow = `0 0 0 2px ${currentColor}`;
            ctx.strokeStyle = currentColor;
        });
    });

    document.querySelectorAll(".stroke-btn").forEach(btn => {
        btn.addEventListener("click", function() {
            document.querySelectorAll(".stroke-btn").forEach(b => {
                b.classList.remove("active");
                b.style.borderColor = "var(--bd)";
                b.style.background = "#FFF";
                b.style.color = "inherit";
            });
            this.classList.add("active");
            currentWidth = parseFloat(this.getAttribute("data-width"));
            this.style.borderColor = "var(--indigo-primary)";
            this.style.background = "rgba(79,70,229,0.1)";
            this.style.color = "var(--indigo-primary)";
            ctx.lineWidth = currentWidth;
        });
    });

    const token = canvas.dataset.mobileToken;
    if (token) {
        startMobileSessionPolling(token);
    }
}

function startDrawing(e) {
    isDrawing = true;
    lastX = e.offsetX;
    lastY = e.offsetY;
}

function draw(e) {
    if (!isDrawing) return;
    hasDrawn = true;
    ctx.beginPath();
    ctx.moveTo(lastX, lastY);
    const midX = (lastX + e.offsetX) / 2;
    const midY = (lastY + e.offsetY) / 2;
    ctx.quadraticCurveTo(lastX, lastY, midX, midY);
    ctx.stroke();
    lastX = e.offsetX;
    lastY = e.offsetY;
}

function stopDrawing() {
    isDrawing = false;
}

function clearSketchCanvas() {
    if (!canvas || !ctx) return;
    const ratio = Math.max(window.devicePixelRatio || 2, 2);
    ctx.clearRect(0, 0, canvas.width / ratio, canvas.height / ratio);
    hasDrawn = false;
}

async function saveSignatureSketch() {
    if (!hasDrawn) {
        alert("Please draw your signature on the sketch pad before saving.");
        return;
    }

    const saveBtn = document.getElementById("saveSketchBtn");
    saveBtn.disabled = true;
    saveBtn.innerHTML = "⏳ Saving Signature...";

    const dataUrl = canvas.toDataURL("image/png");

    try {
        const resp = await fetch("/api/profile/save-signature", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ signature_data: dataUrl })
        });
        const result = await resp.json();

        if (resp.ok && result.success) {
            saveBtn.innerHTML = "✓ Signature Saved!";
            saveBtn.style.background = "var(--emerald)";
            setTimeout(() => window.location.reload(), 600);
        } else {
            document.getElementById("sketchDataInput").value = dataUrl;
            document.getElementById("sketchForm").submit();
        }
    } catch (err) {
        document.getElementById("sketchDataInput").value = dataUrl;
        document.getElementById("sketchForm").submit();
    }
}

function startMobileSessionPolling(token) {
    if (!token) return;
    pollTimer = setInterval(async () => {
        try {
            const resp = await fetch(`/api/signature-session/${token}/status`);
            if (!resp.ok) return;
            const data = await resp.json();

            if (data.status === "completed") {
                clearInterval(pollTimer);
                const statusElem = document.getElementById("mobileSyncStatus");
                if (statusElem) {
                    statusElem.innerHTML = '<span style="color:var(--emerald);">✓ Mobile signature received &amp; synced!</span>';
                }
                const currentImg = document.getElementById("currentSigImg");
                if (currentImg && data.signature_url) {
                    currentImg.src = data.signature_url + "?t=" + Date.now();
                }
                setTimeout(() => window.location.reload(), 800);
            }
        } catch (e) {
            // ignore network jitter during polling
        }
    }, 1500);
}

function toggleUploadFallback() {
    const sec = document.getElementById("uploadFallbackSection");
    if (sec) {
        sec.style.display = sec.style.display === "none" ? "block" : "none";
    }
}

window.addEventListener("DOMContentLoaded", initSignatureCanvas);
