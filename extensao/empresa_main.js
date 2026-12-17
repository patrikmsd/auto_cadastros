// Roda no contexto da própria página do CRM (world MAIN), só para LER qual empresa está aberta: o PowerCRM guarda o
// número dela em window.currentCompanyId (ANCORE 147, VALLE 967). O conteudo.js roda isolado e não enxerga as
// variáveis da página, então o número fica num atributo do <html>, que ele consegue ler. Não muda nada no CRM.
(() => {
  const marcar = () => {
    const id = window.currentCompanyId ?? window.powercrmTenantId;
    const raiz = document.documentElement;
    if (id != null && raiz.dataset.asxEmpresa !== String(id)) raiz.dataset.asxEmpresa = String(id);
  };
  marcar();
  setInterval(marcar, 2000);  // trocar de empresa no CRM recarrega a página, mas o número pode chegar depois do script
})();
