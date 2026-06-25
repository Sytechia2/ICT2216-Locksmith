const boxes = document.querySelectorAll('.totp-digit');
const hidden = document.getElementById('token-hidden');

boxes.forEach((box, i) => {
    box.addEventListener('input', () => {
        box.value = box.value.replace(/\D/g, '').slice(-1);
        if (box.value && i < boxes.length - 1) boxes[i + 1].focus();
        syncHidden();
    });
    box.addEventListener('keydown', e => {
        if (e.key === 'Backspace' && !box.value && i > 0) boxes[i - 1].focus();
    });
    box.addEventListener('paste', e => {
        e.preventDefault();
        const digits = (e.clipboardData.getData('text') || '').replace(/\D/g, '').slice(0, 6);
        digits.split('').forEach((d, j) => { if (boxes[i + j]) boxes[i + j].value = d; });
        const next = Math.min(i + digits.length, boxes.length - 1);
        boxes[next].focus();
        syncHidden();
    });
});

function syncHidden() {
    hidden.value = Array.from(boxes).map(b => b.value).join('');
}

document.getElementById('totp-form').addEventListener('submit', syncHidden);
