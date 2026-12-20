const TAB_COLOURS = { students: '#4F46E5', faculty: '#0891B2', admin: '#DC2626' };

function switchTab(tab) {
    ['students', 'faculty', 'admin'].forEach(t => {
        document.getElementById('panel-' + t).style.display = 'none';
        const btn = document.getElementById('tab-' + t);
        btn.style.background = 'transparent';
        btn.style.color = 'var(--tx-muted)';
    });
    document.getElementById('panel-' + tab).style.display = '';
    const active = document.getElementById('tab-' + tab);
    active.style.background = TAB_COLOURS[tab];
    active.style.color = '#fff';
}

function fillDemo(email) {
    window.location.href = '/demo-login/' + encodeURIComponent(email);
}
