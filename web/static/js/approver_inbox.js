function toggleSelectAll(master) {
    const checkboxes = document.querySelectorAll(".step-select-checkbox");
    checkboxes.forEach(cb => { cb.checked = master.checked; });
    updateBatchBar();
}

function updateBatchBar() {
    const checked = Array.from(document.querySelectorAll(".step-select-checkbox:checked"));
    const bar = document.getElementById("batchActionBar");
    const countText = document.getElementById("selectedCountText");

    document.querySelectorAll(".step-select-checkbox").forEach(cb => {
        const row = document.getElementById("row_" + cb.value);
        if (row) {
            row.style.borderColor = cb.checked ? "var(--indigo-primary)" : "var(--bd)";
            row.style.background = cb.checked ? "rgba(79,70,229,0.03)" : "#FFFFFF";
        }
    });

    if (checked.length > 0) {
        bar.style.display = "flex";
        countText.textContent = `${checked.length} Document(s) Selected`;
    } else {
        bar.style.display = "none";
    }
}

async function submitBatchApproval() {
    const checked = Array.from(document.querySelectorAll(".step-select-checkbox:checked")).map(cb => parseInt(cb.value));
    const pin = document.getElementById("batchPinInput").value.trim();
    const btn = document.getElementById("batchApproveBtn");

    if (checked.length === 0) {
        alert("Please select at least one document.");
        return;
    }
    if (!pin || pin.length < 4) {
        alert("Please enter your 4-6 digit Security PIN to authorize batch approval.");
        document.getElementById("batchPinInput").focus();
        return;
    }

    btn.disabled = true;
    btn.innerHTML = "⏳ Authorizing Batch...";

    try {
        const resp = await fetch("/api/steps/batch-action", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                step_ids: checked,
                action: "approve",
                pin: pin,
                remark: "Batch approved with verified digital credentials."
            })
        });
        const data = await resp.json();
        if (resp.ok && data.success) {
            btn.innerHTML = `✓ ${data.processed_count} Approved!`;
            btn.style.background = "var(--emerald)";
            setTimeout(() => window.location.reload(), 800);
        } else {
            alert(data.error || "Batch approval failed.");
            btn.disabled = false;
            btn.innerHTML = "✓ Batch Approve";
        }
    } catch (err) {
        alert("Network error during batch approval.");
        btn.disabled = false;
        btn.innerHTML = "✓ Batch Approve";
    }
}
