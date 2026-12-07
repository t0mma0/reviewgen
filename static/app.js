(function () {
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const fileName = document.getElementById("file-name");
  const form = document.getElementById("upload-form");
  const btn = document.getElementById("upload-btn");

  if (fileInput) {
    fileInput.addEventListener("change", () => {
      const f = fileInput.files && fileInput.files[0];
      if (f && fileName) {
        fileName.textContent = f.name + " · " + (f.size / 1024 / 1024).toFixed(1) + " MB";
      }
    });
  }

  if (dropzone && fileInput) {
    ["dragenter", "dragover"].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        e.stopPropagation();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length) {
        fileInput.files = files;
        fileInput.dispatchEvent(new Event("change"));
      }
    });
  }

  if (form && btn) {
    form.addEventListener("submit", () => {
      btn.disabled = true;
      btn.textContent = "正在整理…";
    });
  }

  const SETTING_LABELS = {
    coverage: { brief: "精简版", full: "完整版" },
    depth: { normal: "普通", deep: "深度" },
    layout: { compact: "紧凑", loose: "松散" },
    color: { color: "彩色", bw: "黑白" },
    media: { text: "纯文本", rich: "图文并茂" },
  };
  const PRESETS = {
    exam: { coverage: "brief", depth: "normal", layout: "compact", color: "bw", media: "text" },
    study: { coverage: "full", depth: "deep", layout: "loose", color: "color", media: "rich" },
    print: { coverage: "brief", depth: "deep", layout: "compact", color: "bw", media: "text" },
  };
  const summary = document.getElementById("settings-summary");

  function updateSummary() {
    if (!summary) return;
    const parts = ["coverage", "depth", "layout", "color", "media"].map((name) => {
      const checked = document.querySelector('input[name="' + name + '"]:checked');
      return checked ? SETTING_LABELS[name][checked.value] : "";
    });
    summary.textContent = parts.filter(Boolean).join(" · ");
  }

  document.querySelectorAll(".choice input").forEach((input) => {
    input.addEventListener("change", updateSummary);
  });

  document.querySelectorAll("[data-preset]").forEach((button) => {
    button.addEventListener("click", () => {
      const preset = PRESETS[button.dataset.preset];
      if (!preset) return;
      Object.entries(preset).forEach(([name, value]) => {
        const input = document.querySelector('input[name="' + name + '"][value="' + value + '"]');
        if (input) input.checked = true;
      });
      updateSummary();
    });
  });

  updateSummary();

  document.querySelectorAll(".flash-close").forEach((el) => {
    el.addEventListener("click", () => {
      const flash = el.closest(".flash");
      if (flash) flash.remove();
    });
  });

  const tocLinks = Array.from(document.querySelectorAll(".toc nav a"));
  if (tocLinks.length && "IntersectionObserver" in window) {
    const map = new Map();
    tocLinks.forEach((a) => {
      const id = a.getAttribute("href");
      const target = id ? document.querySelector(id) : null;
      if (target) map.set(target, a);
    });
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            tocLinks.forEach((a) => a.classList.remove("active"));
            const link = map.get(entry.target);
            if (link) link.classList.add("active");
          }
        });
      },
      { rootMargin: "-20% 0px -70% 0px", threshold: 0 }
    );
    map.forEach((_, target) => observer.observe(target));
  }

  document.querySelectorAll("[data-copy-target]").forEach((button) => {
    button.addEventListener("click", async () => {
      const target = document.getElementById(button.dataset.copyTarget);
      if (!target) return;
      const text = target.value || target.textContent || "";
      try {
        await navigator.clipboard.writeText(text);
      } catch (err) {
        target.focus();
        target.select();
        document.execCommand("copy");
      }
      const old = button.textContent;
      button.textContent = "已复制";
      setTimeout(() => { button.textContent = old; }, 1600);
    });
  });
})();
