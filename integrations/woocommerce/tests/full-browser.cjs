const {execFileSync} = require('node:child_process');
const path = require('node:path');

module.exports = async (browser, page, type) => {
    await page.waitForURL(url => url.origin === 'http://127.0.0.1:18969' && url.pathname.startsWith('/v1/pay/'));
    const pid = new URL(page.url()).pathname.split('/').pop();
    await page.getByRole('heading', {name:'Pendiente de pago'}).waitFor();
    await page.getByRole('img', {name:'Código QR del cobro'}).waitFor();
    execFileSync(process.env.SP_FULL_STACK,[path.join(__dirname,'../dev/whole_stack.py'),'--settle',pid]);
    await page.reload();
    await page.getByRole('heading', {name:'Pago confirmado'}).waitFor();
    const token = await page.locator('code').innerText();
    const staff = await browser.newPage();
    await staff.goto('http://127.0.0.1:18969/v1/staff');
    for (const expected of [/Entrega registrada/, /Entrega rechazada/]) {
        await staff.getByLabel('Identificador del cobro').fill(pid);
        await staff.getByLabel('Clave del personal').fill('local-demo-staff');
        await staff.getByLabel('Código presentado por el cliente').fill(token);
        await staff.getByRole('button',{name:'Confirmar entrega'}).click();
        await staff.getByText(expected).waitFor();
    }
    await page.reload();
    await page.getByText('Pedido entregado.').waitFor();
    console.log('PASS '+type+' checkout, QR, signed event, paid screen and single redemption: '+pid);
};
