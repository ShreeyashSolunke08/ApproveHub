let canvas, ctx;
let isDrawing = false;
let hasDrawn = false;
let currentColor = "#0F172A";
let currentWidth = 3.2;
let lastX = 0;
let lastY = 0;

function initCanvas() {
    canvas = document.getElementById("mobileCanvas");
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

    canvas.addEventListener("touchstart", function(e) {
        e.preventDefault();
        const touch = e.touches[0];
        const r = canvas.getBoundingClientRect();
        isDrawing = true;
        lastX = touch.clientX - r.left;
        lastY = touch.clientY - r.top;
    }, { passive: false });

    canvas.addEventListener("touchmove", function(e) {
        e.preventDefault();
        if (!isDrawing) return;
        hasDrawn = true;
        const touch = e.touches[0];
        const r = canvas.getBoundingClientRect();
        const curX = touch.clientX - r.left;
        const curY = touch.clientY - r.top;

        ctx.beginPath();
        ctx.moveTo(lastX, lastY);
        const midX = (lastX + curX) / 2;
        const midY = (lastY + curY) / 2;
        ctx.quadraticCurveTo(lastX, lastY, midX, midY);
        ctx.stroke();

        lastX = curX;
        lastY = curY;
    }, { passive: false });

    window.addEventListener("touchend", function() {
        isDrawing = false;
    });

    document.querySelectorAll(".color-dot").forEach(dot => {
        dot.addEventListener("click", function() {
            document.querySelectorAll(".color-dot").forEach(d => d.classList.remove("active"));
            this.classList.add("active");
            currentColor = this.getAttribute("data-color");
            ctx.strokeStyle = currentColor;
        });
    });

    document.querySelectorAll(".stroke-btn").forEach(btn => {
        btn.addEventListener("click", function() {
            document.querySelectorAll(".stroke-btn").forEach(b => {
                b.classList.remove("active");
                b.style.borderColor = "#CBD5E1";
                b.style.background = "#FFF";
                b.style.color = "inherit";
            });
            this.classList.add("active");
            currentWidth = parseFloat(this.getAttribute("data-width"));
            this.style.borderColor = "#4F46E5";
            this.style.background = "rgba(79,70,229,0.1)";
            this.style.color = "#4F46E5";
            ctx.lineWidth = currentWidth;
        });
    });
}

function clearCanvas() {
    if (!canvas || !ctx) return;
    const ratio = Math.max(window.devicePixelRatio || 2, 2);
    ctx.clearRect(0, 0, canvas.width / ratio, canvas.height / ratio);
    hasDrawn = false;
}

async function submitMobileSignature() {
    if (!hasDrawn) {
        alert("Please draw your signature on the screen before submitting.");
        return;
    }

    const btn = document.getElementById("submitBtn");
    const submitUrl = canvas.dataset.submitUrl;
    btn.disabled = true;
    btn.innerHTML = "⏳ Transmitting...";

    const dataUrl = canvas.toDataURL("image/png");

    try {
        const resp = await fetch(submitUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ signature_data: dataUrl })
        });
        const result = await resp.json();

        if (resp.ok && result.success) {
            document.getElementById("signingScreen").style.display = "none";
            document.getElementById("successScreen").style.display = "flex";
        } else {
            alert(result.error || "Failed to submit signature. Please try again.");
            btn.disabled = false;
            btn.innerHTML = "✓ Submit Signature";
        }
    } catch (err) {
        alert("Network error: " + err.message);
        btn.disabled = false;
        btn.innerHTML = "✓ Submit Signature";
    }
}

function resetToSignAgain() {
    document.getElementById("successScreen").style.display = "none";
    document.getElementById("signingScreen").style.display = "flex";
    clearCanvas();
    const btn = document.getElementById("submitBtn");
    btn.disabled = false;
    btn.innerHTML = "✓ Submit Signature";
}

window.addEventListener("DOMContentLoaded", initCanvas);
