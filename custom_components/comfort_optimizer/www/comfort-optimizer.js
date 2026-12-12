const t=globalThis,e=t.ShadowRoot&&(void 0===t.ShadyCSS||t.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,i=Symbol(),s=new WeakMap;let n=class{constructor(t,e,s){if(this._$cssResult$=!0,s!==i)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=t,this.t=e}get styleSheet(){let t=this.o;const i=this.t;if(e&&void 0===t){const e=void 0!==i&&1===i.length;e&&(t=s.get(i)),void 0===t&&((this.o=t=new CSSStyleSheet).replaceSync(this.cssText),e&&s.set(i,t))}return t}toString(){return this.cssText}};const r=e?t=>t:t=>t instanceof CSSStyleSheet?(t=>{let e="";for(const i of t.cssRules)e+=i.cssText;return(t=>new n("string"==typeof t?t:t+"",void 0,i))(e)})(t):t,{is:o,defineProperty:a,getOwnPropertyDescriptor:d,getOwnPropertyNames:l,getOwnPropertySymbols:c,getPrototypeOf:h}=Object,p=globalThis,u=p.trustedTypes,m=u?u.emptyScript:"",f=p.reactiveElementPolyfillSupport,g=(t,e)=>t,_={toAttribute(t,e){switch(e){case Boolean:t=t?m:null;break;case Object:case Array:t=null==t?t:JSON.stringify(t)}return t},fromAttribute(t,e){let i=t;switch(e){case Boolean:i=null!==t;break;case Number:i=null===t?null:Number(t);break;case Object:case Array:try{i=JSON.parse(t)}catch(t){i=null}}return i}},v=(t,e)=>!o(t,e),$={attribute:!0,type:String,converter:_,reflect:!1,useDefault:!1,hasChanged:v};Symbol.metadata??=Symbol("metadata"),p.litPropertyMetadata??=new WeakMap;let y=class extends HTMLElement{static addInitializer(t){this._$Ei(),(this.l??=[]).push(t)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(t,e=$){if(e.state&&(e.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(t)&&((e=Object.create(e)).wrapped=!0),this.elementProperties.set(t,e),!e.noAccessor){const i=Symbol(),s=this.getPropertyDescriptor(t,i,e);void 0!==s&&a(this.prototype,t,s)}}static getPropertyDescriptor(t,e,i){const{get:s,set:n}=d(this.prototype,t)??{get(){return this[e]},set(t){this[e]=t}};return{get:s,set(e){const r=s?.call(this);n?.call(this,e),this.requestUpdate(t,r,i)},configurable:!0,enumerable:!0}}static getPropertyOptions(t){return this.elementProperties.get(t)??$}static _$Ei(){if(this.hasOwnProperty(g("elementProperties")))return;const t=h(this);t.finalize(),void 0!==t.l&&(this.l=[...t.l]),this.elementProperties=new Map(t.elementProperties)}static finalize(){if(this.hasOwnProperty(g("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(g("properties"))){const t=this.properties,e=[...l(t),...c(t)];for(const i of e)this.createProperty(i,t[i])}const t=this[Symbol.metadata];if(null!==t){const e=litPropertyMetadata.get(t);if(void 0!==e)for(const[t,i]of e)this.elementProperties.set(t,i)}this._$Eh=new Map;for(const[t,e]of this.elementProperties){const i=this._$Eu(t,e);void 0!==i&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(t){const e=[];if(Array.isArray(t)){const i=new Set(t.flat(1/0).reverse());for(const t of i)e.unshift(r(t))}else void 0!==t&&e.push(r(t));return e}static _$Eu(t,e){const i=e.attribute;return!1===i?void 0:"string"==typeof i?i:"string"==typeof t?t.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(t=>this.enableUpdating=t),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(t=>t(this))}addController(t){(this._$EO??=new Set).add(t),void 0!==this.renderRoot&&this.isConnected&&t.hostConnected?.()}removeController(t){this._$EO?.delete(t)}_$E_(){const t=new Map,e=this.constructor.elementProperties;for(const i of e.keys())this.hasOwnProperty(i)&&(t.set(i,this[i]),delete this[i]);t.size>0&&(this._$Ep=t)}createRenderRoot(){const i=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return((i,s)=>{if(e)i.adoptedStyleSheets=s.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(const e of s){const s=document.createElement("style"),n=t.litNonce;void 0!==n&&s.setAttribute("nonce",n),s.textContent=e.cssText,i.appendChild(s)}})(i,this.constructor.elementStyles),i}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(t=>t.hostConnected?.())}enableUpdating(t){}disconnectedCallback(){this._$EO?.forEach(t=>t.hostDisconnected?.())}attributeChangedCallback(t,e,i){this._$AK(t,i)}_$ET(t,e){const i=this.constructor.elementProperties.get(t),s=this.constructor._$Eu(t,i);if(void 0!==s&&!0===i.reflect){const n=(void 0!==i.converter?.toAttribute?i.converter:_).toAttribute(e,i.type);this._$Em=t,null==n?this.removeAttribute(s):this.setAttribute(s,n),this._$Em=null}}_$AK(t,e){const i=this.constructor,s=i._$Eh.get(t);if(void 0!==s&&this._$Em!==s){const t=i.getPropertyOptions(s),n="function"==typeof t.converter?{fromAttribute:t.converter}:void 0!==t.converter?.fromAttribute?t.converter:_;this._$Em=s;const r=n.fromAttribute(e,t.type);this[s]=r??this._$Ej?.get(s)??r,this._$Em=null}}requestUpdate(t,e,i,s=!1,n){if(void 0!==t){const r=this.constructor;if(!1===s&&(n=this[t]),i??=r.getPropertyOptions(t),!((i.hasChanged??v)(n,e)||i.useDefault&&i.reflect&&n===this._$Ej?.get(t)&&!this.hasAttribute(r._$Eu(t,i))))return;this.C(t,e,i)}!1===this.isUpdatePending&&(this._$ES=this._$EP())}C(t,e,{useDefault:i,reflect:s,wrapped:n},r){i&&!(this._$Ej??=new Map).has(t)&&(this._$Ej.set(t,r??e??this[t]),!0!==n||void 0!==r)||(this._$AL.has(t)||(this.hasUpdated||i||(e=void 0),this._$AL.set(t,e)),!0===s&&this._$Em!==t&&(this._$Eq??=new Set).add(t))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}const t=this.scheduleUpdate();return null!=t&&await t,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(const[t,e]of this._$Ep)this[t]=e;this._$Ep=void 0}const t=this.constructor.elementProperties;if(t.size>0)for(const[e,i]of t){const{wrapped:t}=i,s=this[e];!0!==t||this._$AL.has(e)||void 0===s||this.C(e,void 0,i,s)}}let t=!1;const e=this._$AL;try{t=this.shouldUpdate(e),t?(this.willUpdate(e),this._$EO?.forEach(t=>t.hostUpdate?.()),this.update(e)):this._$EM()}catch(e){throw t=!1,this._$EM(),e}t&&this._$AE(e)}willUpdate(t){}_$AE(t){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(t)),this.updated(t)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(t){return!0}update(t){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(t){}firstUpdated(t){}};y.elementStyles=[],y.shadowRootOptions={mode:"open"},y[g("elementProperties")]=new Map,y[g("finalized")]=new Map,f?.({ReactiveElement:y}),(p.reactiveElementVersions??=[]).push("2.1.2");const b=globalThis,x=t=>t,w=b.trustedTypes,A=w?w.createPolicy("lit-html",{createHTML:t=>t}):void 0,E="$lit$",S=`lit$${Math.random().toFixed(9).slice(2)}$`,C="?"+S,z=`<${C}>`,k=document,M=()=>k.createComment(""),O=t=>null===t||"object"!=typeof t&&"function"!=typeof t,P=Array.isArray,N="[ \t\n\f\r]",U=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,T=/-->/g,H=/>/g,R=RegExp(`>|${N}(?:([^\\s"'>=/]+)(${N}*=${N}*(?:[^ \t\n\f\r"'\`<>=]|("|')|))|$)`,"g"),j=/'/g,L=/"/g,D=/^(?:script|style|textarea|title)$/i,B=t=>(e,...i)=>({_$litType$:t,strings:e,values:i}),F=B(1),I=B(2),W=Symbol.for("lit-noChange"),q=Symbol.for("lit-nothing"),V=new WeakMap,Z=k.createTreeWalker(k,129);function J(t,e){if(!P(t)||!t.hasOwnProperty("raw"))throw Error("invalid template strings array");return void 0!==A?A.createHTML(e):e}const K=(t,e)=>{const i=t.length-1,s=[];let n,r=2===e?"<svg>":3===e?"<math>":"",o=U;for(let e=0;e<i;e++){const i=t[e];let a,d,l=-1,c=0;for(;c<i.length&&(o.lastIndex=c,d=o.exec(i),null!==d);)c=o.lastIndex,o===U?"!--"===d[1]?o=T:void 0!==d[1]?o=H:void 0!==d[2]?(D.test(d[2])&&(n=RegExp("</"+d[2],"g")),o=R):void 0!==d[3]&&(o=R):o===R?">"===d[0]?(o=n??U,l=-1):void 0===d[1]?l=-2:(l=o.lastIndex-d[2].length,a=d[1],o=void 0===d[3]?R:'"'===d[3]?L:j):o===L||o===j?o=R:o===T||o===H?o=U:(o=R,n=void 0);const h=o===R&&t[e+1].startsWith("/>")?" ":"";r+=o===U?i+z:l>=0?(s.push(a),i.slice(0,l)+E+i.slice(l)+S+h):i+S+(-2===l?e:h)}return[J(t,r+(t[i]||"<?>")+(2===e?"</svg>":3===e?"</math>":"")),s]};class Q{constructor({strings:t,_$litType$:e},i){let s;this.parts=[];let n=0,r=0;const o=t.length-1,a=this.parts,[d,l]=K(t,e);if(this.el=Q.createElement(d,i),Z.currentNode=this.el.content,2===e||3===e){const t=this.el.content.firstChild;t.replaceWith(...t.childNodes)}for(;null!==(s=Z.nextNode())&&a.length<o;){if(1===s.nodeType){if(s.hasAttributes())for(const t of s.getAttributeNames())if(t.endsWith(E)){const e=l[r++],i=s.getAttribute(t).split(S),o=/([.?@])?(.*)/.exec(e);a.push({type:1,index:n,name:o[2],strings:i,ctor:"."===o[1]?et:"?"===o[1]?it:"@"===o[1]?st:tt}),s.removeAttribute(t)}else t.startsWith(S)&&(a.push({type:6,index:n}),s.removeAttribute(t));if(D.test(s.tagName)){const t=s.textContent.split(S),e=t.length-1;if(e>0){s.textContent=w?w.emptyScript:"";for(let i=0;i<e;i++)s.append(t[i],M()),Z.nextNode(),a.push({type:2,index:++n});s.append(t[e],M())}}}else if(8===s.nodeType)if(s.data===C)a.push({type:2,index:n});else{let t=-1;for(;-1!==(t=s.data.indexOf(S,t+1));)a.push({type:7,index:n}),t+=S.length-1}n++}}static createElement(t,e){const i=k.createElement("template");return i.innerHTML=t,i}}function X(t,e,i=t,s){if(e===W)return e;let n=void 0!==s?i._$Co?.[s]:i._$Cl;const r=O(e)?void 0:e._$litDirective$;return n?.constructor!==r&&(n?._$AO?.(!1),void 0===r?n=void 0:(n=new r(t),n._$AT(t,i,s)),void 0!==s?(i._$Co??=[])[s]=n:i._$Cl=n),void 0!==n&&(e=X(t,n._$AS(t,e.values),n,s)),e}class G{constructor(t,e){this._$AV=[],this._$AN=void 0,this._$AD=t,this._$AM=e}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(t){const{el:{content:e},parts:i}=this._$AD,s=(t?.creationScope??k).importNode(e,!0);Z.currentNode=s;let n=Z.nextNode(),r=0,o=0,a=i[0];for(;void 0!==a;){if(r===a.index){let e;2===a.type?e=new Y(n,n.nextSibling,this,t):1===a.type?e=new a.ctor(n,a.name,a.strings,this,t):6===a.type&&(e=new nt(n,this,t)),this._$AV.push(e),a=i[++o]}r!==a?.index&&(n=Z.nextNode(),r++)}return Z.currentNode=k,s}p(t){let e=0;for(const i of this._$AV)void 0!==i&&(void 0!==i.strings?(i._$AI(t,i,e),e+=i.strings.length-2):i._$AI(t[e])),e++}}class Y{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(t,e,i,s){this.type=2,this._$AH=q,this._$AN=void 0,this._$AA=t,this._$AB=e,this._$AM=i,this.options=s,this._$Cv=s?.isConnected??!0}get parentNode(){let t=this._$AA.parentNode;const e=this._$AM;return void 0!==e&&11===t?.nodeType&&(t=e.parentNode),t}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(t,e=this){t=X(this,t,e),O(t)?t===q||null==t||""===t?(this._$AH!==q&&this._$AR(),this._$AH=q):t!==this._$AH&&t!==W&&this._(t):void 0!==t._$litType$?this.$(t):void 0!==t.nodeType?this.T(t):(t=>P(t)||"function"==typeof t?.[Symbol.iterator])(t)?this.k(t):this._(t)}O(t){return this._$AA.parentNode.insertBefore(t,this._$AB)}T(t){this._$AH!==t&&(this._$AR(),this._$AH=this.O(t))}_(t){this._$AH!==q&&O(this._$AH)?this._$AA.nextSibling.data=t:this.T(k.createTextNode(t)),this._$AH=t}$(t){const{values:e,_$litType$:i}=t,s="number"==typeof i?this._$AC(t):(void 0===i.el&&(i.el=Q.createElement(J(i.h,i.h[0]),this.options)),i);if(this._$AH?._$AD===s)this._$AH.p(e);else{const t=new G(s,this),i=t.u(this.options);t.p(e),this.T(i),this._$AH=t}}_$AC(t){let e=V.get(t.strings);return void 0===e&&V.set(t.strings,e=new Q(t)),e}k(t){P(this._$AH)||(this._$AH=[],this._$AR());const e=this._$AH;let i,s=0;for(const n of t)s===e.length?e.push(i=new Y(this.O(M()),this.O(M()),this,this.options)):i=e[s],i._$AI(n),s++;s<e.length&&(this._$AR(i&&i._$AB.nextSibling,s),e.length=s)}_$AR(t=this._$AA.nextSibling,e){for(this._$AP?.(!1,!0,e);t!==this._$AB;){const e=x(t).nextSibling;x(t).remove(),t=e}}setConnected(t){void 0===this._$AM&&(this._$Cv=t,this._$AP?.(t))}}let tt=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(t,e,i,s,n){this.type=1,this._$AH=q,this._$AN=void 0,this.element=t,this.name=e,this._$AM=s,this.options=n,i.length>2||""!==i[0]||""!==i[1]?(this._$AH=Array(i.length-1).fill(new String),this.strings=i):this._$AH=q}_$AI(t,e=this,i,s){const n=this.strings;let r=!1;if(void 0===n)t=X(this,t,e,0),r=!O(t)||t!==this._$AH&&t!==W,r&&(this._$AH=t);else{const s=t;let o,a;for(t=n[0],o=0;o<n.length-1;o++)a=X(this,s[i+o],e,o),a===W&&(a=this._$AH[o]),r||=!O(a)||a!==this._$AH[o],a===q?t=q:t!==q&&(t+=(a??"")+n[o+1]),this._$AH[o]=a}r&&!s&&this.j(t)}j(t){t===q?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,t??"")}};class et extends tt{constructor(){super(...arguments),this.type=3}j(t){this.element[this.name]=t===q?void 0:t}}class it extends tt{constructor(){super(...arguments),this.type=4}j(t){this.element.toggleAttribute(this.name,!!t&&t!==q)}}class st extends tt{constructor(t,e,i,s,n){super(t,e,i,s,n),this.type=5}_$AI(t,e=this){if((t=X(this,t,e,0)??q)===W)return;const i=this._$AH,s=t===q&&i!==q||t.capture!==i.capture||t.once!==i.once||t.passive!==i.passive,n=t!==q&&(i===q||s);s&&this.element.removeEventListener(this.name,this,i),n&&this.element.addEventListener(this.name,this,t),this._$AH=t}handleEvent(t){"function"==typeof this._$AH?this._$AH.call(this.options?.host??this.element,t):this._$AH.handleEvent(t)}}class nt{constructor(t,e,i){this.element=t,this.type=6,this._$AN=void 0,this._$AM=e,this.options=i}get _$AU(){return this._$AM._$AU}_$AI(t){X(this,t)}}const rt=b.litHtmlPolyfillSupport;rt?.(Q,Y),(b.litHtmlVersions??=[]).push("3.3.3");const ot=globalThis;class at extends y{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){const t=super.createRenderRoot();return this.renderOptions.renderBefore??=t.firstChild,t}update(t){const e=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(t),this._$Do=((t,e,i)=>{const s=i?.renderBefore??e;let n=s._$litPart$;if(void 0===n){const t=i?.renderBefore??null;s._$litPart$=n=new Y(e.insertBefore(M(),t),t,void 0,i??{})}return n._$AI(t),n})(e,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return W}}at._$litElement$=!0,at.finalized=!0,ot.litElementHydrateSupport?.({LitElement:at});const dt=ot.litElementPolyfillSupport;function lt(t){return!("error"in t)&&Array.isArray(t.zones)}dt?.({LitElement:at}),(ot.litElementVersions??=[]).push("4.2.2");const ct="comfort-optimizer-edit";function ht(t,e){return t.callWS({type:"comfort_optimizer/get",...void 0===e?{}:{entry_id:e}})}function pt(t){const e=F`
        <div class="k">
            ${t.label}${t.overridden?F`<span class="overridden" title="Overridden for this zone"></span>`:q}
        </div>
        <div class="v"><span>${t.value}</span>${t.stepper?function(t,e){const i=(i,s,n)=>F`
        <button
            type="button"
            aria-label="${n} ${t}"
            ?disabled=${e.pending}
            @click=${()=>e.onStep(i)}
        >${s}</button>
    `;return F`<span class="stepper ${e.pending?"pending":""}" aria-busy=${e.pending}>
        ${i(-1,"-","Decrease")}${i(1,"+","Increase")}
    </span>`}(t.label,t.stepper):q}</div>
    `;return t.onOpen?F`<button type="button" class="cell open" @click=${t.onOpen}>${e}</button>`:F`<div class="cell">${e}</div>`}function ut(t){return F`<div class="grid2">${t.map(pt)}</div>`}const mt="°",ft="--",gt=new Set(["unavailable","unknown",""]);function _t(t,e){if(!e)return;const i=t.states?.[e];return void 0===i||gt.has(i.state)?void 0:i}function vt(t,e){return _t(t,e)?.state}function $t(t){if(null==t||""===t||"boolean"==typeof t)return;const e=Number(t);return Number.isFinite(e)?e:void 0}function yt(t,e){return $t(_t(t,e)?.state)}function bt(t,e){return"on"===_t(t,e)?.state}function xt(t,e=1){const i=10**e;return String(Math.round(t*i)/i)}function wt(t,e=1){return void 0===t?ft:`${xt(t,e)}${mt}`}function At(t,e,i){const s=String(e??i).replace(mt,"").trim().toUpperCase();return s===i.toUpperCase()||"C"!==s&&"F"!==s?t:"C"===s?9*t/5+32:5*(t-32)/9}function Et(t,e){const i=_t(t,e),s=$t(i?.state);if(void 0===i||void 0===s)return ft;const n=String(i.attributes.unit_of_measurement??""),r=s.toFixed(2);return""===n?r:/^[A-Za-z]/.test(n)?`${r} ${n}`:`${n}${r}`}function St(t,e){const i=vt(t,e);return void 0===i?ft:i.slice(0,5)}const Ct=((t,...e)=>{const s=1===t.length?t[0]:e.reduce((e,i,s)=>e+(t=>{if(!0===t._$cssResult$)return t.cssText;if("number"==typeof t)return t;throw Error("Value passed to 'css' function must be a 'css' function result: "+t+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+t[s+1],t[0]);return new n(s,t,i)})`
    :host { display: block; }
    * { box-sizing: border-box; }
    .card {
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border-radius: var(--ha-card-border-radius, 12px);
        box-shadow: var(--ha-card-box-shadow, none);
        border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color));
        color: var(--primary-text-color);
        padding: 14px;
        position: relative;
    }
    button {
        font: inherit; color: inherit; background: none; border: none; padding: 0; cursor: pointer;
    }
    button:disabled { cursor: default; opacity: 0.5; }
    button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    .hrow { display: flex; align-items: center; gap: 10px; }
    .ttl { font-size: 16px; font-weight: 500; flex: 1; }
    .ib {
        width: 30px; height: 30px; border-radius: 50%; display: flex; align-items: center;
        justify-content: center; color: var(--secondary-text-color);
    }
    .ib:hover:not(:disabled) { background: var(--secondary-background-color); }
    .chip {
        font-size: 11px; padding: 3px 9px; border-radius: 10px; font-weight: 500;
        color: var(--warning-color);
        background: color-mix(in srgb, var(--warning-color) 18%, transparent);
    }
    .muted { color: var(--secondary-text-color); font-size: 12px; }
    .empty { margin-top: 8px; }
    .big { font-size: 40px; font-weight: 300; line-height: 1; }
    .bar {
        position: relative; height: 10px; border-radius: 5px; margin: 16px 0 6px;
        background: var(--divider-color);
    }
    .band {
        position: absolute; top: 0; bottom: 0; border-radius: 5px; opacity: 0.85;
        background: linear-gradient(90deg, var(--info-color, #3d7bd9), var(--success-color, #36a372) 50%, var(--warning-color, #e08a3c));
    }
    .mark {
        position: absolute; top: -5px; width: 4px; height: 20px; border-radius: 2px;
        background: var(--primary-text-color); transform: translateX(-2px);
    }
    .scale { display: flex; justify-content: space-between; font-size: 11px; color: var(--secondary-text-color); }
    .reason { margin-top: 10px; font-size: 13px; }
    .sect {
        font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
        color: var(--secondary-text-color); margin-top: 14px;
    }
    .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
    .cell {
        background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px;
        text-align: left; display: block; width: 100%;
    }
    .cell .k { font-size: 11px; color: var(--secondary-text-color); display: flex; align-items: center; gap: 4px; }
    .cell .v { font-size: 15px; margin-top: 2px; display: flex; justify-content: space-between; align-items: center; }
    .overridden { width: 6px; height: 6px; border-radius: 50%; background: var(--primary-color); display: inline-block; }
    .stepper { display: inline-flex; gap: 4px; }
    .stepper button {
        width: 24px; height: 24px; border-radius: 50%; line-height: 1; font-size: 16px;
        color: var(--primary-color);
    }
    .stepper button:hover:not(:disabled) { background: var(--divider-color); }
    .stepper.pending { opacity: 0.6; }
    .spark { height: 60px; margin-top: 8px; display: block; }
    .spark .shade { fill: var(--warning-color); fill-opacity: 0.15; }
    .spark .tband { fill: var(--success-color); fill-opacity: 0.2; stroke: none; }
    .spark .line { fill: none; stroke: var(--primary-text-color); stroke-width: 2; }
    .spark .now { fill: var(--primary-text-color); }
    .switch {
        width: 36px; height: 20px; border-radius: 10px; position: relative; flex: none;
        background: var(--disabled-color, var(--divider-color));
    }
    .switch.on { background: var(--primary-color); }
    .switch .knob {
        position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%;
        background: var(--card-background-color, #fff); transition: transform 0.15s;
    }
    .switch.on .knob { transform: translateX(16px); }
    .stat { display: flex; gap: 8px; margin-top: 12px; }
    .stat > div { flex: 1; background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px; min-width: 0; }
    .stat .n { font-size: 18px; }
    .good { color: var(--success-color); }
    .nrow {
        display: flex; justify-content: space-between; align-items: center; padding: 8px 0;
        border-top: 1px solid var(--divider-color); font-size: 13px;
    }
    .nrow:first-of-type { border-top: none; }
    .error { margin-top: 8px; font-size: 12px; color: var(--error-color); }
    .message { padding: 8px 0; color: var(--secondary-text-color); font-size: 14px; }
    .menu {
        position: absolute; right: 14px; top: 46px; z-index: 2; min-width: 180px; padding: 4px 0;
        background: var(--card-background-color, #fff); border-radius: 8px;
        border: 1px solid var(--divider-color); box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
    }
    .menu button { display: block; width: 100%; text-align: left; padding: 10px 14px; font-size: 14px; }
    .menu button:hover { background: var(--secondary-background-color); }
    .add {
        width: 100%; border: 1px dashed var(--divider-color); border-radius: 12px; padding: 16px;
        text-align: center; color: var(--primary-color); font-size: 14px;
    }
`;class zt extends at{constructor(){super(...arguments),this._status="loading",this._pending=new Set,this._error="",this._menu=!1,this._loading=!1}static{this.styles=Ct}static{this.properties={hass:{attribute:!1},_config:{state:!0},_entry:{state:!0},_status:{state:!0},_pending:{state:!0},_error:{state:!0},_menu:{state:!0}}}setConfig(t){if(!t||"string"!=typeof t.entry_id||""===t.entry_id)throw new Error("entry_id is required");this._config={...t},this._entry=void 0,this._status="loading"}getCardSize(){return 4}disconnectedCallback(){super.disconnectedCallback(),clearTimeout(this._retry),this._retry=void 0}get admin(){return!0===this.hass?.user?.is_admin}willUpdate(t){this.hass&&this._config&&"loading"===this._status&&!this._loading?this._load():t.has("hass")&&"failed"===this._status&&!this._retry&&(this._retry=setTimeout(()=>{this._retry=void 0,this._status="loading"},5e3))}async _load(){const t=this.hass,e=this._config;if(t&&e){this._loading=!0;try{const{entries:i}=await ht(t,e.entry_id);if(e!==this._config)return;const s=i.find(t=>t.entry_id===e.entry_id);void 0!==s&&lt(s)?(this._entry=s,this._status="ready"):this._status="invalid"}catch{this._status="failed"}finally{this._loading=!1}}}async call(t,e,i,s){const n=this.hass;if(this.admin&&n?.callService&&!this._pending.has(t)){this._pending=new Set(this._pending).add(t),this._error="";try{await n.callService(e,i,s)}catch(t){this._error=function(t){return"object"==typeof t&&null!==t&&"code"in t&&"not_loaded"===t.code}(t)?"The home is reloading, try again in a moment":function(t){const e="object"==typeof t&&null!==t&&"message"in t?String(t.message):"string"==typeof t?t:"";return""===e?"The change failed":e}(t)}finally{const e=new Set(this._pending);e.delete(t),this._pending=e}}}toggle(t,e,i){e&&this.call(t,"switch",i?"turn_off":"turn_on",{entity_id:e})}press(t){this._menu=!1,this.call(t,"button","press",{entity_id:t})}numberCell(t,e,i,s={}){const n=this.hass,r=_t(n,e),o=yt(n,e),a={label:t,value:void 0===o?ft:i(o),overridden:!0===r?.attributes.overridden,...s};return this.admin&&e&&void 0!==r&&void 0!==o&&(a.stepper={pending:this._pending.has(e),onStep:t=>{const i=$t(r.attributes.step)??1,s=$t(r.attributes.min)??-1/0,n=$t(r.attributes.max)??1/0,a=function(t,e,i,s,n){if(!Number.isFinite(t)||!Number.isFinite(e)||e<=0)return null;const r=Number.isFinite(i)?i:-1/0,o=Number.isFinite(s)?s:1/0,a=Math.round(1e6*(t+n*e))/1e6;return Math.min(o,Math.max(r,a))}(o,i,s,n,t);null!==a&&this.call(e,"number","set_value",{entity_id:e,value:a})}}),a}comfortCells(t,e){const i=this.hass,s=t,n=t=>wt(t);return[this.numberCell("Max",s.max_temp,n),this.numberCell("Awake min",s.min_temp_awake,n),this.numberCell("Asleep min",s.min_temp_asleep,n),this.numberCell("Humidity",s.humidity_goal,t=>`${xt(t,0)}%`),{label:"Sleep",value:`${St(i,s.sleep_start)}-${St(i,s.sleep_end)}`,onOpen:this.admin?e:void 0},{label:"Away",value:((t,e)=>`${void 0===t?ft:xt(t,0)}-${void 0===e?ft:xt(e,0)}${mt}`)(yt(i,s.unocc_min_temp),yt(i,s.unocc_max_temp)),onOpen:this.admin?e:void 0}]}emit(t,e){this.dispatchEvent(new CustomEvent(t,{detail:e,bubbles:!0,composed:!0}))}message(t){return F`<div class="card"><div class="message">${t}</div></div>`}render(){return this.hass&&"loading"!==this._status?"failed"===this._status?this.message("Comfort Optimizer is not reachable right now"):"invalid"!==this._status&&this._entry?this.renderCard(this._entry):this.message("This home could not be loaded; check its settings"):F`<div class="card"><div class="message">Loading</div></div>`}}const kt=I`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M3 17.25V21h3.75L17.8 9.94l-3.75-3.75L3 17.25zM20.7 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z"/></svg>`,Mt=I`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M12 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm0 2a2 2 0 1 0 0 4 2 2 0 0 0 0-4zm0 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/></svg>`;function Ot(t){return F`
        <button
            type="button"
            role="switch"
            class="switch ${t.on?"on":""}"
            aria-label=${t.label}
            aria-checked=${t.on?"true":"false"}
            ?disabled=${t.disabled}
            @click=${t.onToggle}
        ><span class="knob"></span></button>
    `}const Pt={sensor:"price sensor",schedule:"price schedule",flat:"flat rate"};function Nt(t,e,i){return null==t||!Number.isFinite(t)||null==e||!Number.isFinite(e)||null==i||!Number.isFinite(i)||i<=e?null:function(t,e,i){return Math.min(100,Math.max(0,(t-e)/(i-e)*100))}(t,e,i)}const Ut=330;function Tt(t){return"number"==typeof t&&Number.isFinite(t)}function Ht(t){const e=function(t){const e=t.map(t=>t.price).filter(Tt).sort((t,e)=>t-e);if(0===e.length)return null;const i=Math.floor(e.length/2);return e.length%2==1?e[i]:(e[i-1]+e[i])/2}(t),i=[];return null===e||t.forEach((t,s)=>{if(Tt(t.price)&&t.price>e){const t=i[i.length-1];t&&t.end===s?t.end=s+1:i.push({start:s,end:s+1})}}),i}function Rt(t){if(0===t.length)return F`<div class="muted empty">No plan yet</div>`;const e=t.length,i=t=>1===e?0:t/(e-1)*Ut,s=1===e?Ut:Ut/(e-1),n=t.flatMap(t=>[t.low,t.high,t.t_pred]).filter(Tt),r=n.length?Math.min(...n):0,o=(n.length?Math.max(...n):1)-r||1,a=t=>56-(t-r)/o*52,d=t=>Math.round(10*t)/10,l=Ht(t).map(({start:t,end:e})=>I`<rect class="shade" x=${d(Math.max(0,i(t)-s/2))}
            y="0" width=${d(Math.min(Ut,i(e-1)+s/2)-Math.max(0,i(t)-s/2))}
            height=${60}></rect>`),c=[];let h=[];const p=()=>{if(h.length>0){const e=h.map(e=>`${d(i(e))} ${d(a(t[e].high))}`),s=[...h].reverse().map(e=>`${d(i(e))} ${d(a(t[e].low))}`);c.push(I`<path class="tband" d=${`M${e.join(" L")} L${s.join(" L")} Z`}></path>`)}h=[]};t.forEach((t,e)=>{Tt(t.low)&&Tt(t.high)?h.push(e):p()}),p();let u="",m=!1;t.forEach((t,e)=>{Tt(t.t_pred)?(u+=`${m?"L":"M"}${d(i(e))} ${d(a(t.t_pred))} `,m=!0):m=!1});const f=t[0],g=function(t){const e=Date.parse(t[0].t),i=t.length>1?Date.parse(t[1].t):NaN,s=Number.isFinite(e)&&Number.isFinite(i)?(i-e)/36e5:.25;return s>0?s*t.length:0}(t),_=t=>`${Math.round(g*t)}h`;return F`
        <svg class="spark" viewBox="0 0 ${Ut} ${60}" width="100%" role="img" aria-label="Planned indoor temperature">
            ${l}${c}
            ${u?I`<path class="line" d=${u.trim()}></path>`:""}
            ${Tt(f.t_pred)?I`<circle class="now" cx="0" cy=${d(a(f.t_pred))} r="3"></circle>`:""}
        </svg>
        <div class="scale">
            <span>now</span><span>${_(1/3)}</span><span>${_(2/3)}</span><span>${_(1)}</span>
        </div>
    `}const jt=[{tag:"comfort-optimizer-home-card",name:"Comfort Optimizer home",element:class extends zt{_edit(t){this.emit(ct,{entry_id:this._config.entry_id,zone_id:null,...t?{section:t}:{}})}_delivery(t){const{notify_mode:e,notify_script:i,notify_services:s}=t.home;return"services"===e&&Array.isArray(s)&&s.length>0?` - via ${s.length} notify service${1===s.length?"":"s"}`:"string"==typeof i&&""!==i?` - via ${i}`:""}_switchRow(t,e,i){if(!i)return q;const s=bt(this.hass,i);return F`<div class="nrow"><span>${t}</span>${Ot({label:t,on:s,disabled:!this.admin||this._pending.has(e),onToggle:()=>this.toggle(e,i,s)})}</div>`}renderCard(t){const e=this.hass,i=t.home_entities,s=vt(e,i.enabled),n=t.zones.length,r=[void 0===s?ft:"on"===s?"Running":"Paused",Pt[String(t.home.price_mode)]??"price",`${n} zone${1===n?"":"s"}`].join(" - "),o=vt(e,i.windows_open),a=(t,e,i=!1)=>F`<div><div class="muted">${t}</div><div class="n ${i?"good":""}">${e}</div></div>`,d=(t,i)=>F`<div class="cell"><div class="k">${t}</div><div class="v">${St(e,i)}</div></div>`;return F`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${t.title}</div>
                    ${i.enabled?Ot({label:"Enabled",on:"on"===s,disabled:!this.admin||this._pending.has("enabled"),onToggle:()=>this.toggle("enabled",i.enabled,"on"===s)}):q}
                    ${this.admin?F`<button type="button" class="ib" aria-label="Edit home"
                                @click=${()=>this._edit()}>${kt}</button>`:q}
                </div>
                <div class="muted" style="margin-top:4px;">${r}</div>
                <div class="stat">
                    ${a("Cost today",Et(e,i.cost_today))}
                    ${a("Est. saved",Et(e,i.saved_today),!0)}
                    ${a("Windows",void 0===o?ft:"on"===o?"Open":"Closed")}
                </div>
                <div class="sect">Notifications${this._delivery(t)}</div>
                <div style="margin-top:6px;">
                    ${this._switchRow("Window suggestions","window_suggestions",i.window_suggestions)}
                </div>
                <div class="grid2">${d("Quiet from",i.quiet_start)}${d("Quiet until",i.quiet_end)}</div>
                <div class="sect">Home comfort defaults</div>
                ${ut(this.comfortCells(i,()=>this._edit("comfort")))}
                ${this._error?F`<div class="error" role="alert">${this._error}</div>`:q}
            </div>
        `}}},{tag:"comfort-optimizer-zone-card",name:"Comfort Optimizer zone",element:class extends zt{_zone(t){return t.zones.find(t=>t.zone_id===this._config?.zone_id)}_edit(t,e){this.emit(ct,{entry_id:this._config.entry_id,zone_id:t,...e?{section:e}:{}})}renderCard(t){const e=this.hass,i=this._zone(t);if(!i)return this.message("This zone was not found");const s=i.entities,n=t.unit,r=function(t,e,i){const s=[];for(const n of Array.isArray(e)?e:[]){const e=_t(t,String(n)),r=$t(e?.state);void 0!==e&&void 0!==r&&s.push(At(r,e.attributes.unit_of_measurement,i))}return 0===s.length?void 0:s.reduce((t,e)=>t+e,0)/s.length}(e,i.data.temp_sensors,n),o=function(t,e){const i=[];for(const s of Array.isArray(e)?e:[]){const e=yt(t,String(s));void 0!==e&&i.push(e)}return 0===i.length?void 0:i.reduce((t,e)=>t+e,0)/i.length}(e,i.data.humidity_sensors),a=function(t,e,i){if("string"!=typeof e)return;const s=_t(t,e),n=$t(s?.attributes.temperature);return void 0===s||void 0===n?void 0:At(n,s.attributes.temperature_unit,i)}(e,t.home.weather,n),d=yt(e,s.target_low),l=yt(e,s.target_high),c=yt(e,s.unocc_min_temp)??(void 0===d?void 0:d-4),h=yt(e,s.unocc_max_temp)??(void 0===l?void 0:l+4),p=vt(e,s.reason),u=(m=e.states?.[s.status??""]?.attributes.plan,Array.isArray(m)?m.filter(t=>"object"==typeof t&&null!==t):[]);var m;const f=[{id:s.reset_overrides,text:"Reset to home values"},{id:s.relearn_baseline,text:"Re-learn baseline"}].filter(t=>t.id),g=(t,e,i=!1)=>F`<div><div class="muted">${t}</div><div class="n ${i?"good":""}">${e}</div></div>`,_=yt(e,s.minutes_outside_today),v=this.comfortCells(s,()=>this._edit(i.zone_id,"comfort"));return F`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${i.title}</div>
                    ${bt(e,s.shadow_mode)?F`<span class="chip">Shadow</span>`:q}
                    ${this.admin?F`<button type="button" class="ib" aria-label="Edit zone"
                                @click=${()=>this._edit(i.zone_id)}>${kt}</button>`:q}
                    ${this.admin&&f.length>0?F`<button type="button" class="ib" aria-label="More actions"
                                aria-haspopup="menu" aria-expanded=${this._menu?"true":"false"}
                                @click=${()=>this._menu=!this._menu}>${Mt}</button>`:q}
                </div>
                ${this._menu&&this.admin?F`<div class="menu" role="menu">
                          ${f.map(t=>F`<button type="button" role="menuitem"
                              ?disabled=${this._pending.has(t.id)}
                              @click=${()=>this.press(t.id)}>${t.text}</button>`)}
                      </div>`:q}
                <div class="hrow" style="margin-top:12px; align-items:flex-end;">
                    <div class="big">${wt(r)}</div>
                    <div class="muted" style="margin-bottom:4px;">
                        ${void 0===o?ft:`${Math.round(o)}%`} RH${void 0===a?q:` - outside ${xt(a,0)}${mt}`}
                    </div>
                </div>
                ${function({indoor:t,low:e,high:i,scaleMin:s,scaleMax:n}){const r=Nt(t,s,n),o=Nt(e,s,n),a=Nt(i,s,n),d=t=>void 0===t?"--":xt(t);return F`
        <div class="bar">
            ${null!==o&&null!==a?F`<div class="band" style="left:${o}%; right:${100-a}%"></div>`:q}
            ${null!==r?F`<div class="mark" style="left:${r}%"></div>`:q}
        </div>
        <div class="scale">
            <span>${d(s)}</span><span>${d(e)}</span>
            <span>${d(i)}</span><span>${d(n)}</span>
        </div>
    `}({indoor:r,low:d,high:l,scaleMin:c,scaleMax:h})}
                ${p?F`<div class="reason">${p}</div>`:q}
                <div class="sect">Next 36 hours</div>
                ${Rt(u)}
                <div class="sect">Comfort settings</div>
                ${ut(v)}
                ${this._error?F`<div class="error" role="alert">${this._error}</div>`:q}
                <div class="stat">
                    ${g("Cost today",Et(e,s.cost_today))}
                    ${g("Est. saved",Et(e,s.saved_today),!0)}
                    ${g("Minutes outside",void 0===_?ft:xt(_,0))}
                </div>
            </div>
        `}}},{tag:"comfort-optimizer-add-zone-card",name:"Comfort Optimizer add zone",element:class extends zt{getCardSize(){return 1}renderCard(t){return this.admin?F`<button type="button" class="add" @click=${()=>this.emit("comfort-optimizer-add-zone",{entry_id:this._config.entry_id})}
        >+ Add zone</button>`:F``}}}];function Lt(t){return{type:"grid",cards:[t]}}class Dt extends HTMLElement{static async generate(t,e){const{entries:i}=await ht(e),s=!0===e.user?.is_admin,n=[];for(const t of i.filter(lt)){n.push(Lt({type:"custom:comfort-optimizer-home-card",entry_id:t.entry_id}));for(const e of t.zones)n.push(Lt({type:"custom:comfort-optimizer-zone-card",entry_id:t.entry_id,zone_id:e.zone_id}));s&&n.push(Lt({type:"custom:comfort-optimizer-add-zone-card",entry_id:t.entry_id}))}return 0===n.length&&n.push(Lt({type:"markdown",content:"# Comfort Optimizer is not set up\n\nAdd the Comfort Optimizer integration under Settings, Devices & services, then reload this dashboard."})),{title:"Comfort Optimizer",views:[{type:"sections",title:"Comfort Optimizer",path:"comfort-optimizer",max_columns:2,sections:n}]}}}const Bt="ll-strategy-dashboard-comfort-optimizer",Ft="comfort-optimizer";customElements.get(Bt)||customElements.define(Bt,Dt),window.customCards=window.customCards||[];for(const{tag:t,name:e,element:i}of jt)customElements.get(t)||customElements.define(t,i),window.customCards.some(e=>e.type===t)||window.customCards.push({type:t,name:e});window.customStrategies=window.customStrategies||[],window.customStrategies.some(t=>t.type===Ft)||window.customStrategies.push({description:"Controls and zones of your Comfort Optimizer homes.",documentationURL:"https://github.com/zybron/ha-comfort-optimizer",name:"Comfort Optimizer",strategyType:"dashboard",type:Ft});
