"use strict";
(() => {
  const password = document.getElementById("password");
  const confirm = document.getElementById("confirm_password");
  const strength = document.getElementById("passwordStrength");
  function validate() {
    const value = password.value;
    strength.hidden = !value;
    strength.value =
      Number(value.length >= 8) +
      Number(/[a-z]/.test(value) && /[A-Z]/.test(value)) +
      Number(/\d/.test(value)) +
      Number(/[^a-zA-Z\d]/.test(value));
    confirm.setCustomValidity(
      confirm.value && confirm.value !== value ? "两次输入的密码不一致" : "",
    );
  }
  password.addEventListener("input", validate);
  confirm.addEventListener("input", validate);
})();
