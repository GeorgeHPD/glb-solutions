(()=>{
  const system=window.matchMedia('(prefers-color-scheme: dark)');
  let theme='auto';
  try {theme=localStorage.getItem('glb-theme')||'auto';}catch{}
  function apply(){
    document.documentElement.dataset.theme=theme==='dark'||(theme==='auto' && system.matches)?'dark':'light';
  }
  apply();
  system.addEventListener('change',apply);
  document.addEventListener('DOMContentLoaded',()=>{
    const choice=document.getElementById('theme');
    if(!choice)return;
    choice.value=theme;
    choice.onchange=()=>{
      theme=choice.value;
      try{localStorage.setItem('glb-theme',theme);}catch{}
      apply();
    };
  });
})();
