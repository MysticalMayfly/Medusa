const { readFileSync } = require('node:fs');
const { initializeTestEnvironment } = require('@firebase/rules-unit-testing');
const { doc, setDoc } = require('firebase/firestore');

(async () => {
  const env = await initializeTestEnvironment({projectId:'demo-medusa', firestore:{rules:readFileSync('firestore.rules','utf8')}});
  try {
    await env.withSecurityRulesDisabled(async context => {
      await setDoc(doc(context.firestore(),'meta/catalogue'), {schema_version:2,revision:1,publishing:true});
      await setDoc(doc(context.firestore(),'catalogue/MD000001'), {medusa_id:'MD000001', title:'Updated film',kind:'movie',revision:2,deleted:false});
      await setDoc(doc(context.firestore(),'catalogue/MS000001'), {medusa_id:'MS000001',revision:2,deleted:true});
      await setDoc(doc(context.firestore(),'meta/changes-2'), {schema_version:2,revision:2,changed:['MD000001'],deleted:['MS000001']});
      await setDoc(doc(context.firestore(),'meta/catalogue'), {schema_version:2,revision:2,publishing:false});
    });
    console.log('Published an isolated test delta');
  } finally { await env.cleanup(); }
})().catch(error => {console.error(error);process.exitCode=1});
