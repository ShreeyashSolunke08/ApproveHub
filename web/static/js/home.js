function switchConsoleTab(mode) {
    const tabs = document.querySelectorAll('.hero-console-tab');
    tabs.forEach(t => t.classList.remove('active'));

    const tabLogin = document.getElementById('tabContentLogin');
    const tabDemo = document.getElementById('tabContentDemo');
    const tabVerify = document.getElementById('tabContentVerify');
    const tabQr = document.getElementById('tabContentQr');

    if (mode === 'login') {
        tabs[0].classList.add('active');
        if (tabLogin) tabLogin.style.display = 'block';
        if (tabDemo) tabDemo.style.display = 'none';
        if (tabVerify) tabVerify.style.display = 'none';
        if (tabQr) tabQr.style.display = 'none';
    } else if (mode === 'demo') {
        tabs[1].classList.add('active');
        if (tabLogin) tabLogin.style.display = 'none';
        if (tabDemo) tabDemo.style.display = 'block';
        if (tabVerify) tabVerify.style.display = 'none';
        if (tabQr) tabQr.style.display = 'none';
    } else if (mode === 'verify') {
        tabs[2].classList.add('active');
        if (tabLogin) tabLogin.style.display = 'none';
        if (tabDemo) tabDemo.style.display = 'none';
        if (tabVerify) tabVerify.style.display = 'block';
        if (tabQr) tabQr.style.display = 'none';
    } else if (mode === 'qr') {
        tabs[3].classList.add('active');
        if (tabLogin) tabLogin.style.display = 'none';
        if (tabDemo) tabDemo.style.display = 'none';
        if (tabVerify) tabVerify.style.display = 'none';
        if (tabQr) tabQr.style.display = 'block';
    }
}

function switchHomeDemoTab(tab) {
    const panels = ['students', 'faculty', 'admin'];
    const colours = { students: '#4F46E5', faculty: '#0891B2', admin: '#DC2626' };
    panels.forEach(p => {
        const pan = document.getElementById('homePanel-' + p);
        const btn = document.getElementById('homeTab-' + p);
        if (pan) pan.style.display = (p === tab) ? 'block' : 'none';
        if (btn) {
            if (p === tab) {
                btn.style.background = colours[p];
                btn.style.color = '#FFFFFF';
            } else {
                btn.style.background = 'transparent';
                btn.style.color = '#64748B';
            }
        }
    });
}

function switchMiniDemoTab(role) {
    ['s', 'f', 'a'].forEach(r => {
        const p = document.getElementById('miniPanel-' + r);
        const b = document.getElementById('miniTab-' + r);
        if (p) p.style.display = (r === role) ? 'flex' : 'none';
        if (b) {
            b.style.background = (r === role) ? '#4F46E5' : 'transparent';
            b.style.color = (r === role) ? '#FFFFFF' : '#64748B';
        }
    });
}

function setSampleVerify(code) {
    const inp = document.getElementById('consoleApprovalInput');
    if (inp) {
        inp.value = code;
    }
}

function handleDirectVerify(e, form) {
    e.preventDefault();
    const input = form.querySelector('input[type="text"]') || document.getElementById("directApprovalInput") || document.getElementById("consoleApprovalInput");
    const code = input ? input.value.trim() : "";
    if (code) {
        window.location.href = "/verify/" + encodeURIComponent(code);
    }
}
