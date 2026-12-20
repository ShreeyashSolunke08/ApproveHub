let currentDocPage = 1;
let totalDocPages = 1;
let currentSelectedElement = null;

function getPlaceMarksConfig() {
    const el = document.getElementById('a4Canvas');
    return {
        docId: el?.dataset.docId,
        submitUrl: el?.dataset.submitUrl
    };
}

async function loadDocInfo() {
    const { docId } = getPlaceMarksConfig();
    if (!docId) return;
    try {
        const resp = await fetch(`/api/documents/${docId}/pages-info`);
        const data = await resp.json();
        if (data && data.total_pages) {
            totalDocPages = data.total_pages;
            const totEl = document.getElementById('totDocPages');
            if (totEl) totEl.textContent = totalDocPages;
        }
    } catch (e) {
        // fallback default 1
    }
}

function changeDocPage(delta) {
    const { docId } = getPlaceMarksConfig();
    let next = currentDocPage + delta;
    if (next < 1) next = 1;
    if (next > totalDocPages) next = totalDocPages;
    if (next !== currentDocPage) {
        currentDocPage = next;
        document.getElementById('curDocPage').textContent = currentDocPage;
        document.getElementById('realDocPageImg').src = `/api/documents/${docId}/page/${currentDocPage}/render?t=${Date.now()}`;
    }
}

function resizeMark(stepNum, deltaW, deltaH) {
    const mark = document.getElementById(`mark_${stepNum}`);
    if (!mark) return;
    const curW = parseInt(mark.style.width) || 150;
    const curH = parseInt(mark.style.height) || 55;
    const newW = Math.max(90, Math.min(280, curW + deltaW));
    const newH = Math.max(35, Math.min(130, curH + deltaH));

    mark.style.width = newW + 'px';
    mark.style.height = newH + 'px';

    const ptsW = Math.round((newW / 500) * 595.0);
    const ptsH = Math.round((newH / 707) * 842.0);
    mark.dataset.widthPts = ptsW;
    mark.dataset.heightPts = ptsH;

    const dim = document.getElementById(`dim_${stepNum}`);
    if (dim) dim.textContent = `${ptsW}×${ptsH} pt`;
}

function resizeQr(delta) {
    const qr = document.getElementById('qrMark');
    if (!qr) return;
    const cur = parseInt(qr.style.width) || 72;
    const newSize = Math.max(45, Math.min(130, cur + delta));
    qr.style.width = newSize + 'px';
    qr.style.height = newSize + 'px';

    const pts = Math.round((newSize / 500) * 595.0);
    qr.dataset.qrSize = pts;
    const txt = document.getElementById('qrDimText');
    if (txt) txt.textContent = `${pts} pt`;
}

function setCanvasScale(widthPx) {
    const canvas = document.getElementById('a4Canvas');
    if (!canvas) return;
    const heightPx = Math.round(widthPx * 1.4142);
    canvas.style.width = widthPx + 'px';
    canvas.style.height = heightPx + 'px';
}

function selectMark(el) {
    document.querySelectorAll('.stamp-mark, .qr-stamp-mark').forEach(m => {
        m.classList.remove('active-selected-mark');
        m.style.outline = 'none';
    });
    currentSelectedElement = el;
    el.classList.add('active-selected-mark');
    el.style.outline = '2.5px solid #4F46E5';
    el.style.outlineOffset = '2px';

    const label = document.getElementById('selectedMarkLabel');
    if (label) {
        const isQr = el.classList.contains('qr-stamp-mark');
        const name = isQr ? 'QR Verification Code' : (el.querySelector('.mark-name')?.textContent?.trim() || 'Signature Mark');
        label.innerHTML = `Selected: <strong style="color:#0F172A;">${name}</strong> <span style="font-family:monospace;font-size:11px;">(X:${parseInt(el.style.left) || 0}px, Y:${parseInt(el.style.top) || 0}px)</span>`;
    }
}

function nudgeSelected(dx, dy) {
    if (!currentSelectedElement) {
        const first = document.querySelector('.stamp-mark') || document.querySelector('.qr-stamp-mark');
        if (first) selectMark(first);
        else return;
    }
    const el = currentSelectedElement;
    const canvas = document.getElementById('a4Canvas');
    const pRect = canvas.getBoundingClientRect();

    const curLeft = parseFloat(el.style.left) || 0;
    const curTop = parseFloat(el.style.top) || 0;
    const newX = Math.round(Math.max(0, Math.min(curLeft + dx, pRect.width - el.offsetWidth)));
    const newY = Math.round(Math.max(0, Math.min(curTop + dy, pRect.height - el.offsetHeight)));

    el.style.left = `${newX}px`;
    el.style.top = `${newY}px`;
    el.dataset.posX = (newX / pRect.width).toFixed(4);
    el.dataset.posY = (newY / pRect.height).toFixed(4);

    const label = document.getElementById('selectedMarkLabel');
    if (label) {
        const isQr = el.classList.contains('qr-stamp-mark');
        const name = isQr ? 'QR Verification Code' : (el.querySelector('.mark-name')?.textContent?.trim() || 'Signature Mark');
        label.innerHTML = `Selected: <strong style="color:#0F172A;">${name}</strong> <span style="font-family:monospace;font-size:11px;">(X:${newX}px, Y:${newY}px)</span>`;
    }
}

window.addEventListener('keydown', (e) => {
    if (!currentSelectedElement) return;
    if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
        if (['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
        e.preventDefault();
        const step = e.shiftKey ? 5 : 1;
        let dx = 0, dy = 0;
        if (e.key === 'ArrowLeft') dx = -step;
        if (e.key === 'ArrowRight') dx = step;
        if (e.key === 'ArrowUp') dy = -step;
        if (e.key === 'ArrowDown') dy = step;
        nudgeSelected(dx, dy);
    }
});

function initAdvancedMarks() {
    const canvas = document.getElementById('a4Canvas');
    if (!canvas) return;
    document.querySelectorAll('.stamp-mark, .qr-stamp-mark').forEach(el => {
        setupElementDragAndResize(el, canvas);
    });
    const initial = document.querySelector('.stamp-mark');
    if (initial) selectMark(initial);
}

function setupElementDragAndResize(el, canvas) {
    const grip = el.querySelector('.resize-grip');
    let isDragging = false;
    let isResizing = false;
    let startX = 0, startY = 0;
    let startLeft = 0, startTop = 0;
    let startWidth = 0, startHeight = 0;

    if (grip) {
        grip.addEventListener('pointerdown', (e) => {
            e.stopPropagation();
            selectMark(el);
            isResizing = true;
            el.classList.add('resizing');
            grip.setPointerCapture(e.pointerId);
            startX = e.clientX;
            startY = e.clientY;
            startWidth = el.offsetWidth;
            startHeight = el.offsetHeight;
            e.preventDefault();
        });

        grip.addEventListener('pointermove', (e) => {
            if (!isResizing) return;
            const deltaX = e.clientX - startX;
            const deltaY = e.clientY - startY;
            const newW = Math.max(el.classList.contains('qr-stamp-mark') ? 45 : 90, startWidth + deltaX);
            const newH = el.classList.contains('qr-stamp-mark') ? newW : Math.max(35, startHeight + deltaY);

            el.style.width = newW + 'px';
            el.style.height = newH + 'px';

            const ptsW = Math.round((newW / 500) * 595.0);
            const ptsH = Math.round((newH / 707) * 842.0);

            if (el.classList.contains('qr-stamp-mark')) {
                el.dataset.qrSize = ptsW;
                const txt = document.getElementById('qrDimText');
                if (txt) txt.textContent = `${ptsW} pt`;
            } else {
                el.dataset.widthPts = ptsW;
                el.dataset.heightPts = ptsH;
                const dim = el.querySelector('.dim-badge');
                if (dim) dim.textContent = `${ptsW}×${ptsH} pt`;
            }
        });

        grip.addEventListener('pointerup', (e) => {
            if (isResizing) {
                grip.releasePointerCapture(e.pointerId);
                isResizing = false;
                el.classList.remove('resizing');
            }
        });
    }

    el.addEventListener('pointerdown', (e) => {
        if (e.target.closest('.resize-grip') || e.target.closest('.mark-ctrl-btn')) return;
        selectMark(el);
        isDragging = true;
        el.setPointerCapture(e.pointerId);
        const rect = el.getBoundingClientRect();
        const pRect = canvas.getBoundingClientRect();
        startX = e.clientX;
        startY = e.clientY;
        startLeft = rect.left - pRect.left;
        startTop = rect.top - pRect.top;
        e.preventDefault();
    });

    el.addEventListener('pointermove', (e) => {
        if (!isDragging) return;
        const pRect = canvas.getBoundingClientRect();
        const deltaX = e.clientX - startX;
        const deltaY = e.clientY - startY;
        const newX = Math.round(Math.max(0, Math.min(startLeft + deltaX, pRect.width - el.offsetWidth)));
        const newY = Math.round(Math.max(0, Math.min(startTop + deltaY, pRect.height - el.offsetHeight)));

        el.style.left = `${newX}px`;
        el.style.top = `${newY}px`;
        el.dataset.posX = (newX / pRect.width).toFixed(4);
        el.dataset.posY = (newY / pRect.height).toFixed(4);

        const label = document.getElementById('selectedMarkLabel');
        if (label) {
            const isQr = el.classList.contains('qr-stamp-mark');
            const name = isQr ? 'QR Verification Code' : (el.querySelector('.mark-name')?.textContent?.trim() || 'Signature Mark');
            label.innerHTML = `Selected: <strong style="color:#0F172A;">${name}</strong> <span style="font-family:monospace;font-size:11px;">(X:${newX}px, Y:${newY}px)</span>`;
        }
    });

    el.addEventListener('pointerup', (e) => {
        if (isDragging) {
            el.releasePointerCapture(e.pointerId);
            isDragging = false;
        }
    });
}

function resetToStandardLayout() {
    const mark1 = document.getElementById('mark_1');
    const mark2 = document.getElementById('mark_2');
    const qr = document.getElementById('qrMark');

    if (qr) {
        qr.style.left = '390px';
        qr.style.top = '20px';
        qr.style.width = '72px';
        qr.style.height = '72px';
        qr.dataset.posX = '0.78';
        qr.dataset.posY = '0.03';
        qr.dataset.qrSize = '54';
        const txt = document.getElementById('qrDimText');
        if (txt) txt.textContent = '54 pt';
    }
    if (mark1) {
        mark1.style.left = '35px';
        mark1.style.top = '510px';
        mark1.style.width = '150px';
        mark1.style.height = '55px';
        mark1.dataset.posX = '0.07';
        mark1.dataset.posY = '0.72';
        mark1.dataset.widthPts = '140';
        mark1.dataset.heightPts = '50';
        const dim1 = document.getElementById('dim_1');
        if (dim1) dim1.textContent = '140×50 pt';
    }
    if (mark2) {
        mark2.style.left = '260px';
        mark2.style.top = '510px';
        mark2.style.width = '150px';
        mark2.style.height = '55px';
        mark2.dataset.posX = '0.52';
        mark2.dataset.posY = '0.72';
        mark2.dataset.widthPts = '140';
        mark2.dataset.heightPts = '50';
        const dim2 = document.getElementById('dim_2');
        if (dim2) dim2.textContent = '140×50 pt';
    }
}

async function submitApprovalChain() {
    const { submitUrl } = getPlaceMarksConfig();
    const btn = document.getElementById('submitChainBtn');
    btn.disabled = true;
    btn.textContent = "Routing Document...";

    const stepCards = document.querySelectorAll('.step-card');
    const stepsPayload = [];

    stepCards.forEach((card, idx) => {
        const stepNum = card.dataset.step;
        const nameSelect = card.querySelector('.name-select');
        const mark = document.getElementById(`mark_${stepNum}`);
        const markType = card.querySelector(`input[name="mark_type_${stepNum}"]:checked`)?.value || 'signature';

        if (nameSelect && nameSelect.value) {
            stepsPayload.push({
                approver_id: nameSelect.value,
                page_no: currentDocPage,
                pos_x: parseFloat(mark?.dataset.posX || (0.08 + idx * 0.45)),
                pos_y: parseFloat(mark?.dataset.posY || 0.72),
                width_pts: parseFloat(mark?.dataset.widthPts || 140.0),
                height_pts: parseFloat(mark?.dataset.heightPts || 50.0),
                mark_type: markType
            });
        }
    });

    if (stepsPayload.length === 0) {
        alert("Please select at least one approver.");
        btn.disabled = false;
        btn.textContent = "Confirm Placements & Route Request →";
        return;
    }

    const qrMark = document.getElementById('qrMark');
    const qrPayload = {
        pos_x: parseFloat(qrMark?.dataset.posX || 0.78),
        pos_y: parseFloat(qrMark?.dataset.posY || 0.03),
        page_no: currentDocPage,
        qr_size: parseFloat(qrMark?.dataset.qrSize || 54.0)
    };

    try {
        const resp = await fetch(submitUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                steps: stepsPayload,
                qr_position: qrPayload
            })
        });
        const res = await resp.json();
        if (resp.ok && res.success) {
            window.location.href = res.redirect_url;
        } else {
            alert(res.error || "Failed to configure approval chain.");
            btn.disabled = false;
            btn.textContent = "Confirm Placements & Route Request →";
        }
    } catch (err) {
        alert("Network error.");
        btn.disabled = false;
        btn.textContent = "Confirm Placements & Route Request →";
    }
}

window.addEventListener('DOMContentLoaded', () => {
    loadDocInfo();
    initAdvancedMarks();
});
