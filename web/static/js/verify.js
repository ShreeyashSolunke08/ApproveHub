function switchVerifyTab(tabName, btn) {
    document.querySelectorAll('.verify-tab-pane').forEach(el => { el.style.display = 'none'; });
    document.querySelectorAll('.app-segmented-tab').forEach(el => el.classList.remove('active'));
    const target = document.getElementById('verify-tab-' + tabName);
    if (target) target.style.display = 'block';
    if (btn) btn.classList.add('active');
}

async function uploadAndVerifyHash() {
    const fileInput = document.getElementById('verifyFileInput');
    const resultDiv = document.getElementById('uploadVerifyResult');
    if (!fileInput.files.length) {
        alert("Please select a PDF file first.");
        return;
    }
    resultDiv.innerHTML = '<div style="color:var(--indigo-primary);padding:12px;background:#EEF2FF;border-radius:10px;">⏳ Computing 256-bit cryptographic digest and matching against institutional ledger...</div>';
    const formData = new FormData();
    formData.append("file", fileInput.files[0]);

    try {
        const resp = await fetch("/api/verify/upload-hash", {
            method: "POST",
            body: formData
        });
        const data = await resp.json();
        if (resp.ok && data.valid) {
            resultDiv.innerHTML = `
                <div style="color:#047857;font-weight:600;background:#F0FDF4;padding:16px;border-radius:12px;border:1.5px solid rgba(16,185,129,0.3);">
                    <div style="font-size:15px;font-weight:800;margin-bottom:4px;">✓ Authentic Institutional Document Verified</div>
                    <div style="font-size:12.5px;color:#065F46;">${data.message}</div>
                    <div style="margin-top:8px;font-size:11.5px;font-family:monospace;word-break:break-all;">
                        Title: <b>${data.title}</b><br>
                        SHA-256: ${data.hash}
                    </div>
                </div>
            `;
        } else {
            resultDiv.innerHTML = `
                <div style="color:#BE123C;font-weight:600;background:#FFF1F2;padding:16px;border-radius:12px;border:1.5px solid rgba(225,29,72,0.3);">
                    <div style="font-size:15px;font-weight:800;margin-bottom:4px;">✕ Verification Failure / Tamper Detected</div>
                    <div style="font-size:12.5px;color:#9F1239;">${data.message || data.error}</div>
                    <div style="margin-top:8px;font-size:11.5px;font-family:monospace;word-break:break-all;">
                        Computed Hash: ${data.hash || 'N/A'}
                    </div>
                </div>
            `;
        }
    } catch (err) {
        resultDiv.innerHTML = `<div style="color:var(--rose);padding:12px;background:#FFF1F2;border-radius:10px;">Network error during verification.</div>`;
    }
}
