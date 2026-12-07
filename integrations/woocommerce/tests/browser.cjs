// Run once per checkout, after selecting its page as woocommerce_checkout_page_id.
const { chromium } = require('playwright');
(async () => {
    const [base, product, pageId, type] = process.argv.slice(2);
    const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, headless: true });
    try {
        const page = await browser.newPage({ locale: 'en-US' });
        page.setDefaultTimeout(25000);
        if (!process.env.SP_FULL_STACK) await page.route('https://screen.sentinel.invalid/pay/**', route =>
            route.fulfill({ contentType: 'text/html', body: '<h1>Simulación local del destino de C</h1>' }));
        await page.goto(base + '/?add-to-cart=' + product);
        await page.goto(base + '/?page_id=' + pageId);
        await page.getByText('CoDi con SentinelPay (pruebas)', {exact:true}).first().waitFor({state:'visible'});
        const fill = async (selector, value) => {
            const field = page.locator(selector).first();
            if (await field.isVisible()) await field.fill(value);
        };
        if (type === 'classic') {
            await page.locator('#billing_country').selectOption('MX', { force: true });
            await page.locator('#billing_state').selectOption('DF', { force: true });
            for (const [key, value] of Object.entries({first_name:'Ana',last_name:'Prueba',address_1:'Calle Uno 12',city:'Ciudad de México',postcode:'06000',phone:'5512345678',email:'demo@example.invalid'})) {
                await fill('#billing_' + key, value);
            }
            await page.locator('#payment_method_sentinelpay').check({force:true}).catch(async e => {
                if (!await page.locator('#payment_method_sentinelpay').isChecked()) throw e;
            });
            await page.locator('#place_order').click();
        } else {
            await page.locator('#email').fill('demo@example.invalid');
            await page.locator('#billing-country').selectOption('MX');
            const state = page.locator('#billing-state');
            if (await state.isVisible()) await state.selectOption('DF');
            for (const [key, value] of Object.entries({first_name:'Ana',last_name:'Prueba',address_1:'Calle Uno 12',city:'Ciudad de México',postcode:'06000',phone:'5512345678'})) {
                await fill('#billing-' + key, value);
            }
            await page.getByRole('button', {name:/place order/i}).click();
        }
        if (process.env.SP_FULL_STACK) {
            await require('./full-browser.cjs')(browser, page, type);
            return;
        }
        await page.waitForURL(/^https:\/\/screen\.sentinel\.invalid\/pay\/mock_[0-9a-f]+$/);
        console.log('PASS ' + type + ' browser checkout redirects to sandbox payment screen');
    } finally {
        await browser.close();
    }
})().catch(error => {console.error(error); process.exitCode = 1;});
