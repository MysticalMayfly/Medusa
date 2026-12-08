const { readFileSync } = require('node:fs');
const { initializeTestEnvironment } = require('@firebase/rules-unit-testing');
const { doc, setDoc } = require('firebase/firestore');

(async () => {
  const env = await initializeTestEnvironment({projectId:'demo-medusa',
    firestore:{rules:readFileSync('firestore.rules','utf8')}});
  try {
    await env.withSecurityRulesDisabled(async context => {
      await setDoc(doc(context.firestore(),'meta/changes-1'), {schema_version:2,revision:1,changed:['MD000001','MS000001'],deleted:[]});
      await setDoc(doc(context.firestore(),'meta/catalogue'), {schema_version:2,revision:1,publishing:false});
      await setDoc(doc(context.firestore(),'catalogue/MD000001'), {medusa_id:'MD000001', title:'Emulator film',kind:'movie',revision:1,deleted:false});
      await setDoc(doc(context.firestore(),'catalogue/MS000001'), {medusa_id:'MS000001', title:'Emulator show',kind:'show',revision:1,deleted:false});
    });
    console.log('Seeded isolated Firestore emulator');
  } finally { await env.cleanup(); }
})().catch(error => { console.error(error); process.exitCode=1; });
