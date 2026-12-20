function switchDetailTab(tabName, btn) {
    document.querySelectorAll('.detail-tab-pane').forEach(el => { el.style.display = 'none'; });
    document.querySelectorAll('.app-segmented-tab').forEach(el => el.classList.remove('active'));

    const target = document.getElementById('tab-pane-' + tabName);
    if (target) target.style.display = 'block';
    if (btn) btn.classList.add('active');
}

async function submitComplianceFix(docId) {
    const fileInput = document.getElementById('complianceFileInput');
    if (!fileInput.files.length) {
        alert("Please select a corrected PDF document.");
        return;
    }
    const formData = new FormData();
    formData.append("file", fileInput.files[0]);

    try {
        const resp = await fetch(`/api/documents/${docId}/fulfil`, {
            method: "POST",
            body: formData
        });
        const data = await resp.json();
        if (resp.ok && data.success) {
            alert("Corrected document uploaded! Returned to authority for review.");
            window.location.reload();
        } else {
            alert(data.error || "Failed to submit correction.");
        }
    } catch (err) {
        alert("Upload error.");
    }
}
