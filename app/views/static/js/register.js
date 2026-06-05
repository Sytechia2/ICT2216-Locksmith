document.addEventListener("DOMContentLoaded", function () {
    const phoneInput = document.querySelector("#phone");
    const utilsUrl = phoneInput.dataset.utilsUrl;

    const iti = window.intlTelInput(phoneInput, {
        initialCountry: "sg",
        separateDialCode: true
    });


    document.querySelector("form").addEventListener("submit", function () {
        const fullNumber = iti.getNumber();
        console.log("Phone submitted:", fullNumber);
        phoneInput.value = fullNumber;
    });
});
