const $ = (id) => document.getElementById(id);
chrome.storage.local.get({ secret: "" }).then(({ secret }) => { $("secret").value = secret; });
$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await chrome.storage.local.set({ secret: $("secret").value });
  $("status").textContent = "Saved. It applies to your next dictation.";
});
