(function () {
    function clampQuantity(input) {
        var min = Number(input.min || 1);
        var max = Number(input.max || Number.MAX_SAFE_INTEGER);
        var value = Number(input.value || min);

        if (!Number.isFinite(value) || value < min) {
            value = min;
        }
        if (value > max) {
            value = max;
        }

        input.value = String(value);
        return value;
    }

    document.querySelectorAll("[data-stepper]").forEach(function (stepper) {
        var form = stepper.closest("form");
        var input = stepper.querySelector("[data-quantity-input]");
        if (!form || !input) {
            return;
        }

        stepper.querySelectorAll("[data-step]").forEach(function (button) {
            button.addEventListener("click", function () {
                var next = clampQuantity(input) + Number(button.dataset.step || 0);
                input.value = String(next);
                clampQuantity(input);
                form.requestSubmit();
            });
        });

        input.addEventListener("change", function () {
            clampQuantity(input);
            form.requestSubmit();
        });
    });

    var cardNumberInput = document.querySelector("[data-card-number]");
    if (cardNumberInput) {
        cardNumberInput.addEventListener("input", function () {
            var digits = cardNumberInput.value.replace(/\D/g, "").slice(0, 16);
            cardNumberInput.value = digits.replace(/(.{4})/g, "$1 ").trim();
        });
    }

    var monthInput = document.querySelector("[data-expiry-month]");
    var yearInput = document.querySelector("[data-expiry-year]");
    var feedback = document.querySelector("[data-expiry-feedback]");

    function updateExpiryHint() {
        if (!monthInput || !yearInput || !feedback) {
            return;
        }

        var month = Number(monthInput.value);
        var year = Number(yearInput.value);
        if (!monthInput.value && !yearInput.value) {
            feedback.textContent = "";
            return;
        }

        if (!Number.isInteger(month) || month < 1 || month > 12) {
            feedback.textContent = "Use a month from 01 to 12 for a cleaner demo checkout.";
            return;
        }

        if (!Number.isInteger(year)) {
            feedback.textContent = "Use a four-digit year for a cleaner demo checkout.";
            return;
        }

        var now = new Date();
        var currentYear = now.getFullYear();
        var currentMonth = now.getMonth() + 1;

        if (year < currentYear || (year === currentYear && month < currentMonth)) {
            feedback.textContent = "This expiry date looks like it is in the past. Sandbox checkout still ignores payment data.";
            return;
        }

        feedback.textContent = "";
    }

    [monthInput, yearInput].forEach(function (input) {
        if (!input) {
            return;
        }
        input.addEventListener("input", updateExpiryHint);
    });
})();
