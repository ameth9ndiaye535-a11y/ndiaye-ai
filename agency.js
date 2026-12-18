
(()=>{const landing=document.getElementById("agencyLanding");if(!landing)return;
const nav=landing.querySelector(".agency-nav"),menu=landing.querySelector(".agency-menu");
menu?.addEventListener("click",()=>{const open=nav.classList.toggle("menu-open");menu.setAttribute("aria-expanded",String(open));});
landing.querySelectorAll('a[href^="#"]').forEach(link=>link.addEventListener("click",e=>{const target=document.querySelector(link.getAttribute("href"));if(target){e.preventDefault();target.scrollIntoView({behavior:"smooth",block:"start"});nav.classList.remove("menu-open");menu?.setAttribute("aria-expanded","false");}}));
landing.querySelectorAll("[data-open-auth]").forEach(button=>button.addEventListener("click",()=>{landing.hidden=true;const auth=document.getElementById("authScreen");auth.hidden=false;document.getElementById("authMessage").textContent="Connectez-vous pour accéder à votre espace de travail.";document.getElementById("authEmail")?.focus();window.scrollTo({top:0,behavior:"instant"});}));
})();
