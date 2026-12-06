(() => {
    const settings = window.wc.wcSettings.getSetting('sentinelpay_data', {});
    const el = window.wp.element.createElement;
    const description = el('p', null, settings.description);
    window.wc.wcBlocksRegistry.registerPaymentMethod({
        name: 'sentinelpay',
        label: el('span', null, settings.title),
        ariaLabel: settings.title,
        content: description,
        edit: description,
        canMakePayment: () => Boolean(settings.title),
        supports: { features: settings.supports || [] }
    });
})();
