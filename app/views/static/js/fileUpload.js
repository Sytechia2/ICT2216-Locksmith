document.addEventListener("DOMContentLoaded", function() {
    const fileInput = document.getElementById('proof_photo');
    const fileNameTarget = document.getElementById('file-chosen-name');

    if (fileInput) {
        console.log("File input script: Listener attached successfully.");
        fileInput.addEventListener('change', function() {
            console.log("File input script: 'change' event detected.");
            if (this.files && this.files.length > 0) {
                console.log("File input script: File selected:", this.files[0].name);
                fileNameTarget.textContent = this.files[0].name;
                fileNameTarget.classList.add('file-selected');
            } else {
                console.log("File input script: No file selected or selection cleared.");
                fileNameTarget.textContent = "No file selected";
                fileNameTarget.classList.remove('file-selected');
            }
        });
    } else {
        console.error("File input script: Could not find element with ID 'proof_photo'.");
    }
});