document.addEventListener("DOMContentLoaded", function() {
    const fileInput = document.getElementById('proof_photo');
    const fileNameTarget = document.getElementById('file-chosen-name');

    if (fileInput) {
        fileInput.addEventListener('change', function() {
            if (this.files && this.files.length > 0) {
                fileNameTarget.textContent = this.files[0].name;
                fileNameTarget.classList.add('file-selected');
            } else {
                fileNameTarget.textContent = "No file selected";
                fileNameTarget.classList.remove('file-selected');
            }
        });
    }
});
