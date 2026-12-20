let activeCustomAction = "";

function openActionModal(action) {
    activeCustomAction = action;
    const modal = document.getElementById("actionModal");
    const title = document.getElementById("actionModalTitle");
    const reasonGrp = document.getElementById("reasonGroup");

    if (action === "pending") {
        title.textContent = "Keep Document Pending";
        reasonGrp.style.display = "none";
    } else {
        title.textContent = "Request Compliance / Revision";
        reasonGrp.style.display = "block";
    }
    modal.classList.add("active");
}

function closeActionModal() {
    document.getElementById("actionModal").classList.remove("active");
}

async function submitCustomAction() {
    const modal = document.getElementById("actionModal");
    const actionUrl = modal.dataset.actionUrl;
    const redirectUrl = modal.dataset.redirectUrl;
    const reason = document.getElementById("actionReason").value;
    const remark = document.getElementById("actionRemark").value;

    const resp = await fetch(actionUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            action: activeCustomAction,
            reject_reason: reason,
            remark: remark
        })
    });
    const data = await resp.json();
    if (resp.ok && data.success) {
        window.location.href = redirectUrl;
    } else {
        alert(data.error || "Action failed.");
    }
}

function clearPin() {
    if (typeof currentPin !== "undefined") {
        currentPin = "";
        if (typeof updatePinDots === "function") updatePinDots();
    }
}
