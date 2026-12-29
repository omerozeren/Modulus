// PDF yalnızca önizleme açılınca indirilir; büyük dosyalar sayfayı yavaşlatmaz.
for (const box of document.querySelectorAll(".pdfbox")) box.addEventListener("toggle", () => {
  const frame = box.querySelector("iframe");
  if (box.open && !frame.src) frame.src = frame.dataset.src;
});
