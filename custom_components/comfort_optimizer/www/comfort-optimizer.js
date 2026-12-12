const t=globalThis,e=t.ShadowRoot&&(void 0===t.ShadyCSS||t.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,i=Symbol(),s=new WeakMap;let n=class{constructor(t,e,s){if(this._$cssResult$=!0,s!==i)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=t,this.t=e}get styleSheet(){let t=this.o;const i=this.t;if(e&&void 0===t){const e=void 0!==i&&1===i.length;e&&(t=s.get(i)),void 0===t&&((this.o=t=new CSSStyleSheet).replaceSync(this.cssText),e&&s.set(i,t))}return t}toString(){return this.cssText}};const o=e?t=>t:t=>t instanceof CSSStyleSheet?(t=>{let e="";for(const i of t.cssRules)e+=i.cssText;return(t=>new n("string"==typeof t?t:t+"",void 0,i))(e)})(t):t,{is:r,defineProperty:a,getOwnPropertyDescriptor:d,getOwnPropertyNames:l,getOwnPropertySymbols:c,getPrototypeOf:h}=Object,p=globalThis,u=p.trustedTypes,m=u?u.emptyScript:"",_=p.reactiveElementPolyfillSupport,f=(t,e)=>t,g={toAttribute(t,e){switch(e){case Boolean:t=t?m:null;break;case Object:case Array:t=null==t?t:JSON.stringify(t)}return t},fromAttribute(t,e){let i=t;switch(e){case Boolean:i=null!==t;break;case Number:i=null===t?null:Number(t);break;case Object:case Array:try{i=JSON.parse(t)}catch(t){i=null}}return i}},v=(t,e)=>!r(t,e),$={attribute:!0,type:String,converter:g,reflect:!1,useDefault:!1,hasChanged:v};Symbol.metadata??=Symbol("metadata"),p.litPropertyMetadata??=new WeakMap;let y=class extends HTMLElement{static addInitializer(t){this._$Ei(),(this.l??=[]).push(t)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(t,e=$){if(e.state&&(e.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(t)&&((e=Object.create(e)).wrapped=!0),this.elementProperties.set(t,e),!e.noAccessor){const i=Symbol(),s=this.getPropertyDescriptor(t,i,e);void 0!==s&&a(this.prototype,t,s)}}static getPropertyDescriptor(t,e,i){const{get:s,set:n}=d(this.prototype,t)??{get(){return this[e]},set(t){this[e]=t}};return{get:s,set(e){const o=s?.call(this);n?.call(this,e),this.requestUpdate(t,o,i)},configurable:!0,enumerable:!0}}static getPropertyOptions(t){return this.elementProperties.get(t)??$}static _$Ei(){if(this.hasOwnProperty(f("elementProperties")))return;const t=h(this);t.finalize(),void 0!==t.l&&(this.l=[...t.l]),this.elementProperties=new Map(t.elementProperties)}static finalize(){if(this.hasOwnProperty(f("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(f("properties"))){const t=this.properties,e=[...l(t),...c(t)];for(const i of e)this.createProperty(i,t[i])}const t=this[Symbol.metadata];if(null!==t){const e=litPropertyMetadata.get(t);if(void 0!==e)for(const[t,i]of e)this.elementProperties.set(t,i)}this._$Eh=new Map;for(const[t,e]of this.elementProperties){const i=this._$Eu(t,e);void 0!==i&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(t){const e=[];if(Array.isArray(t)){const i=new Set(t.flat(1/0).reverse());for(const t of i)e.unshift(o(t))}else void 0!==t&&e.push(o(t));return e}static _$Eu(t,e){const i=e.attribute;return!1===i?void 0:"string"==typeof i?i:"string"==typeof t?t.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(t=>this.enableUpdating=t),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(t=>t(this))}addController(t){(this._$EO??=new Set).add(t),void 0!==this.renderRoot&&this.isConnected&&t.hostConnected?.()}removeController(t){this._$EO?.delete(t)}_$E_(){const t=new Map,e=this.constructor.elementProperties;for(const i of e.keys())this.hasOwnProperty(i)&&(t.set(i,this[i]),delete this[i]);t.size>0&&(this._$Ep=t)}createRenderRoot(){const i=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return((i,s)=>{if(e)i.adoptedStyleSheets=s.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(const e of s){const s=document.createElement("style"),n=t.litNonce;void 0!==n&&s.setAttribute("nonce",n),s.textContent=e.cssText,i.appendChild(s)}})(i,this.constructor.elementStyles),i}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(t=>t.hostConnected?.())}enableUpdating(t){}disconnectedCallback(){this._$EO?.forEach(t=>t.hostDisconnected?.())}attributeChangedCallback(t,e,i){this._$AK(t,i)}_$ET(t,e){const i=this.constructor.elementProperties.get(t),s=this.constructor._$Eu(t,i);if(void 0!==s&&!0===i.reflect){const n=(void 0!==i.converter?.toAttribute?i.converter:g).toAttribute(e,i.type);this._$Em=t,null==n?this.removeAttribute(s):this.setAttribute(s,n),this._$Em=null}}_$AK(t,e){const i=this.constructor,s=i._$Eh.get(t);if(void 0!==s&&this._$Em!==s){const t=i.getPropertyOptions(s),n="function"==typeof t.converter?{fromAttribute:t.converter}:void 0!==t.converter?.fromAttribute?t.converter:g;this._$Em=s;const o=n.fromAttribute(e,t.type);this[s]=o??this._$Ej?.get(s)??o,this._$Em=null}}requestUpdate(t,e,i,s=!1,n){if(void 0!==t){const o=this.constructor;if(!1===s&&(n=this[t]),i??=o.getPropertyOptions(t),!((i.hasChanged??v)(n,e)||i.useDefault&&i.reflect&&n===this._$Ej?.get(t)&&!this.hasAttribute(o._$Eu(t,i))))return;this.C(t,e,i)}!1===this.isUpdatePending&&(this._$ES=this._$EP())}C(t,e,{useDefault:i,reflect:s,wrapped:n},o){i&&!(this._$Ej??=new Map).has(t)&&(this._$Ej.set(t,o??e??this[t]),!0!==n||void 0!==o)||(this._$AL.has(t)||(this.hasUpdated||i||(e=void 0),this._$AL.set(t,e)),!0===s&&this._$Em!==t&&(this._$Eq??=new Set).add(t))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}const t=this.scheduleUpdate();return null!=t&&await t,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(const[t,e]of this._$Ep)this[t]=e;this._$Ep=void 0}const t=this.constructor.elementProperties;if(t.size>0)for(const[e,i]of t){const{wrapped:t}=i,s=this[e];!0!==t||this._$AL.has(e)||void 0===s||this.C(e,void 0,i,s)}}let t=!1;const e=this._$AL;try{t=this.shouldUpdate(e),t?(this.willUpdate(e),this._$EO?.forEach(t=>t.hostUpdate?.()),this.update(e)):this._$EM()}catch(e){throw t=!1,this._$EM(),e}t&&this._$AE(e)}willUpdate(t){}_$AE(t){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(t)),this.updated(t)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(t){return!0}update(t){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(t){}firstUpdated(t){}};y.elementStyles=[],y.shadowRootOptions={mode:"open"},y[f("elementProperties")]=new Map,y[f("finalized")]=new Map,_?.({ReactiveElement:y}),(p.reactiveElementVersions??=[]).push("2.1.2");const b=globalThis,x=t=>t,w=b.trustedTypes,A=w?w.createPolicy("lit-html",{createHTML:t=>t}):void 0,C="$lit$",E=`lit$${Math.random().toFixed(9).slice(2)}$`,S="?"+E,k=`<${S}>`,z=document,M=()=>z.createComment(""),O=t=>null===t||"object"!=typeof t&&"function"!=typeof t,P=Array.isArray,N="[ \t\n\f\r]",U=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,T=/-->/g,R=/>/g,H=RegExp(`>|${N}(?:([^\\s"'>=/]+)(${N}*=${N}*(?:[^ \t\n\f\r"'\`<>=]|("|')|))|$)`,"g"),L=/'/g,j=/"/g,D=/^(?:script|style|textarea|title)$/i,q=t=>(e,...i)=>({_$litType$:t,strings:e,values:i}),F=q(1),B=q(2),I=Symbol.for("lit-noChange"),W=Symbol.for("lit-nothing"),V=new WeakMap,K=z.createTreeWalker(z,129);function Z(t,e){if(!P(t)||!t.hasOwnProperty("raw"))throw Error("invalid template strings array");return void 0!==A?A.createHTML(e):e}const J=(t,e)=>{const i=t.length-1,s=[];let n,o=2===e?"<svg>":3===e?"<math>":"",r=U;for(let e=0;e<i;e++){const i=t[e];let a,d,l=-1,c=0;for(;c<i.length&&(r.lastIndex=c,d=r.exec(i),null!==d);)c=r.lastIndex,r===U?"!--"===d[1]?r=T:void 0!==d[1]?r=R:void 0!==d[2]?(D.test(d[2])&&(n=RegExp("</"+d[2],"g")),r=H):void 0!==d[3]&&(r=H):r===H?">"===d[0]?(r=n??U,l=-1):void 0===d[1]?l=-2:(l=r.lastIndex-d[2].length,a=d[1],r=void 0===d[3]?H:'"'===d[3]?j:L):r===j||r===L?r=H:r===T||r===R?r=U:(r=H,n=void 0);const h=r===H&&t[e+1].startsWith("/>")?" ":"";o+=r===U?i+k:l>=0?(s.push(a),i.slice(0,l)+C+i.slice(l)+E+h):i+E+(-2===l?e:h)}return[Z(t,o+(t[i]||"<?>")+(2===e?"</svg>":3===e?"</math>":"")),s]};class Q{constructor({strings:t,_$litType$:e},i){let s;this.parts=[];let n=0,o=0;const r=t.length-1,a=this.parts,[d,l]=J(t,e);if(this.el=Q.createElement(d,i),K.currentNode=this.el.content,2===e||3===e){const t=this.el.content.firstChild;t.replaceWith(...t.childNodes)}for(;null!==(s=K.nextNode())&&a.length<r;){if(1===s.nodeType){if(s.hasAttributes())for(const t of s.getAttributeNames())if(t.endsWith(C)){const e=l[o++],i=s.getAttribute(t).split(E),r=/([.?@])?(.*)/.exec(e);a.push({type:1,index:n,name:r[2],strings:i,ctor:"."===r[1]?et:"?"===r[1]?it:"@"===r[1]?st:tt}),s.removeAttribute(t)}else t.startsWith(E)&&(a.push({type:6,index:n}),s.removeAttribute(t));if(D.test(s.tagName)){const t=s.textContent.split(E),e=t.length-1;if(e>0){s.textContent=w?w.emptyScript:"";for(let i=0;i<e;i++)s.append(t[i],M()),K.nextNode(),a.push({type:2,index:++n});s.append(t[e],M())}}}else if(8===s.nodeType)if(s.data===S)a.push({type:2,index:n});else{let t=-1;for(;-1!==(t=s.data.indexOf(E,t+1));)a.push({type:7,index:n}),t+=E.length-1}n++}}static createElement(t,e){const i=z.createElement("template");return i.innerHTML=t,i}}function X(t,e,i=t,s){if(e===I)return e;let n=void 0!==s?i._$Co?.[s]:i._$Cl;const o=O(e)?void 0:e._$litDirective$;return n?.constructor!==o&&(n?._$AO?.(!1),void 0===o?n=void 0:(n=new o(t),n._$AT(t,i,s)),void 0!==s?(i._$Co??=[])[s]=n:i._$Cl=n),void 0!==n&&(e=X(t,n._$AS(t,e.values),n,s)),e}class G{constructor(t,e){this._$AV=[],this._$AN=void 0,this._$AD=t,this._$AM=e}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(t){const{el:{content:e},parts:i}=this._$AD,s=(t?.creationScope??z).importNode(e,!0);K.currentNode=s;let n=K.nextNode(),o=0,r=0,a=i[0];for(;void 0!==a;){if(o===a.index){let e;2===a.type?e=new Y(n,n.nextSibling,this,t):1===a.type?e=new a.ctor(n,a.name,a.strings,this,t):6===a.type&&(e=new nt(n,this,t)),this._$AV.push(e),a=i[++r]}o!==a?.index&&(n=K.nextNode(),o++)}return K.currentNode=z,s}p(t){let e=0;for(const i of this._$AV)void 0!==i&&(void 0!==i.strings?(i._$AI(t,i,e),e+=i.strings.length-2):i._$AI(t[e])),e++}}class Y{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(t,e,i,s){this.type=2,this._$AH=W,this._$AN=void 0,this._$AA=t,this._$AB=e,this._$AM=i,this.options=s,this._$Cv=s?.isConnected??!0}get parentNode(){let t=this._$AA.parentNode;const e=this._$AM;return void 0!==e&&11===t?.nodeType&&(t=e.parentNode),t}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(t,e=this){t=X(this,t,e),O(t)?t===W||null==t||""===t?(this._$AH!==W&&this._$AR(),this._$AH=W):t!==this._$AH&&t!==I&&this._(t):void 0!==t._$litType$?this.$(t):void 0!==t.nodeType?this.T(t):(t=>P(t)||"function"==typeof t?.[Symbol.iterator])(t)?this.k(t):this._(t)}O(t){return this._$AA.parentNode.insertBefore(t,this._$AB)}T(t){this._$AH!==t&&(this._$AR(),this._$AH=this.O(t))}_(t){this._$AH!==W&&O(this._$AH)?this._$AA.nextSibling.data=t:this.T(z.createTextNode(t)),this._$AH=t}$(t){const{values:e,_$litType$:i}=t,s="number"==typeof i?this._$AC(t):(void 0===i.el&&(i.el=Q.createElement(Z(i.h,i.h[0]),this.options)),i);if(this._$AH?._$AD===s)this._$AH.p(e);else{const t=new G(s,this),i=t.u(this.options);t.p(e),this.T(i),this._$AH=t}}_$AC(t){let e=V.get(t.strings);return void 0===e&&V.set(t.strings,e=new Q(t)),e}k(t){P(this._$AH)||(this._$AH=[],this._$AR());const e=this._$AH;let i,s=0;for(const n of t)s===e.length?e.push(i=new Y(this.O(M()),this.O(M()),this,this.options)):i=e[s],i._$AI(n),s++;s<e.length&&(this._$AR(i&&i._$AB.nextSibling,s),e.length=s)}_$AR(t=this._$AA.nextSibling,e){for(this._$AP?.(!1,!0,e);t!==this._$AB;){const e=x(t).nextSibling;x(t).remove(),t=e}}setConnected(t){void 0===this._$AM&&(this._$Cv=t,this._$AP?.(t))}}let tt=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(t,e,i,s,n){this.type=1,this._$AH=W,this._$AN=void 0,this.element=t,this.name=e,this._$AM=s,this.options=n,i.length>2||""!==i[0]||""!==i[1]?(this._$AH=Array(i.length-1).fill(new String),this.strings=i):this._$AH=W}_$AI(t,e=this,i,s){const n=this.strings;let o=!1;if(void 0===n)t=X(this,t,e,0),o=!O(t)||t!==this._$AH&&t!==I,o&&(this._$AH=t);else{const s=t;let r,a;for(t=n[0],r=0;r<n.length-1;r++)a=X(this,s[i+r],e,r),a===I&&(a=this._$AH[r]),o||=!O(a)||a!==this._$AH[r],a===W?t=W:t!==W&&(t+=(a??"")+n[r+1]),this._$AH[r]=a}o&&!s&&this.j(t)}j(t){t===W?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,t??"")}};class et extends tt{constructor(){super(...arguments),this.type=3}j(t){this.element[this.name]=t===W?void 0:t}}class it extends tt{constructor(){super(...arguments),this.type=4}j(t){this.element.toggleAttribute(this.name,!!t&&t!==W)}}class st extends tt{constructor(t,e,i,s,n){super(t,e,i,s,n),this.type=5}_$AI(t,e=this){if((t=X(this,t,e,0)??W)===I)return;const i=this._$AH,s=t===W&&i!==W||t.capture!==i.capture||t.once!==i.once||t.passive!==i.passive,n=t!==W&&(i===W||s);s&&this.element.removeEventListener(this.name,this,i),n&&this.element.addEventListener(this.name,this,t),this._$AH=t}handleEvent(t){"function"==typeof this._$AH?this._$AH.call(this.options?.host??this.element,t):this._$AH.handleEvent(t)}}class nt{constructor(t,e,i){this.element=t,this.type=6,this._$AN=void 0,this._$AM=e,this.options=i}get _$AU(){return this._$AM._$AU}_$AI(t){X(this,t)}}const ot=b.litHtmlPolyfillSupport;ot?.(Q,Y),(b.litHtmlVersions??=[]).push("3.3.3");const rt=globalThis;class at extends y{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){const t=super.createRenderRoot();return this.renderOptions.renderBefore??=t.firstChild,t}update(t){const e=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(t),this._$Do=((t,e,i)=>{const s=i?.renderBefore??e;let n=s._$litPart$;if(void 0===n){const t=i?.renderBefore??null;s._$litPart$=n=new Y(e.insertBefore(M(),t),t,void 0,i??{})}return n._$AI(t),n})(e,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return I}}at._$litElement$=!0,at.finalized=!0,rt.litElementHydrateSupport?.({LitElement:at});const dt=rt.litElementPolyfillSupport;function lt(t){return!("error"in t)&&Array.isArray(t.zones)}dt?.({LitElement:at}),(rt.litElementVersions??=[]).push("4.2.2");const ct="comfort-optimizer-edit",ht="comfort-optimizer-refresh";function pt(t,e){return t.callWS({type:"comfort_optimizer/get",...void 0===e?{}:{entry_id:e}})}function ut(t){return F`
        <button
            type="button"
            role="switch"
            class="switch ${t.on?"on":""}"
            aria-label=${t.label}
            aria-checked=${t.on?"true":"false"}
            ?disabled=${t.disabled}
            @click=${t.onToggle}
        ><span class="knob"></span></button>
    `}function mt(t){const e=F`
        <div class="k">
            ${t.label}${t.overridden?F`<span class="overridden" title="Overridden for this zone"></span>`:W}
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
    </span>`}(t.label,t.stepper):W}</div>
    `;return t.onOpen?F`<button type="button" class="cell open" @click=${t.onOpen}>${e}</button>`:F`<div class="cell">${e}</div>`}function _t(t){return F`<div class="grid2">${t.map(mt)}</div>`}const ft="°",gt="--",vt=new Set(["unavailable","unknown",""]);function $t(t,e){if(!e)return;const i=t.states?.[e];return void 0===i||vt.has(i.state)?void 0:i}function yt(t,e){return $t(t,e)?.state}function bt(t){if(null==t||""===t||"boolean"==typeof t)return;const e=Number(t);return Number.isFinite(e)?e:void 0}function xt(t,e){return bt($t(t,e)?.state)}function wt(t,e=1){const i=10**e;return String(Math.round(t*i)/i)}function At(t,e=1){return void 0===t?gt:`${wt(t,e)}${ft}`}function Ct(t,e,i){const s=String(e??i).replace(ft,"").trim().toUpperCase();return s===i.toUpperCase()||"C"!==s&&"F"!==s?t:"C"===s?9*t/5+32:5*(t-32)/9}function Et(t,e){const i=$t(t,e),s=bt(i?.state);if(void 0===i||void 0===s)return gt;const n=String(i.attributes.unit_of_measurement??""),o=s.toFixed(2);return""===n?o:/^[A-Za-z]/.test(n)?`${o} ${n}`:`${n}${o}`}function St(t,e){const i=yt(t,e);return void 0===i?gt:i.slice(0,5)}const kt=((t,...e)=>{const s=1===t.length?t[0]:e.reduce((e,i,s)=>e+(t=>{if(!0===t._$cssResult$)return t.cssText;if("number"==typeof t)return t;throw Error("Value passed to 'css' function must be a 'css' function result: "+t+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+t[s+1],t[0]);return new n(s,t,i)})`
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
`;class zt extends at{constructor(){super(...arguments),this._status="loading",this._pending=new Set,this._error="",this._menu=!1,this._seq=0,this._onRefresh=t=>{const e=t.detail?.entry_id;this._config&&this.hass&&(void 0===e||e===this._config.entry_id)&&(this._requested=this._config,this._load(this._config))}}static{this.styles=kt}static{this.properties={hass:{attribute:!1},_config:{state:!0},_entry:{state:!0},_status:{state:!0},_pending:{state:!0},_error:{state:!0},_menu:{state:!0}}}setConfig(t){if(!t||"string"!=typeof t.entry_id||""===t.entry_id)throw new Error("entry_id is required");this._config={...t},this._entry=void 0,this._status="loading"}getCardSize(){return 4}connectedCallback(){super.connectedCallback(),window.addEventListener(ht,this._onRefresh)}disconnectedCallback(){super.disconnectedCallback(),window.removeEventListener(ht,this._onRefresh),clearTimeout(this._retry),this._retry=void 0}get admin(){return!0===this.hass?.user?.is_admin}willUpdate(t){this.hass&&this._config&&"loading"===this._status&&this._requested!==this._config?(this._requested=this._config,this._load(this._config)):t.has("hass")&&"failed"===this._status&&!this._retry&&(this._retry=setTimeout(()=>{this._retry=void 0,this._requested=void 0,this._status="loading"},5e3))}async _load(t){const e=this.hass;if(!e)return;const i=++this._seq;try{const{entries:s}=await pt(e,t.entry_id);if(i!==this._seq)return;const n=s.find(e=>e.entry_id===t.entry_id);void 0!==n&&lt(n)?(this._entry=n,this._status="ready"):this._status="invalid"}catch{i===this._seq&&void 0===this._entry&&(this._status="failed")}}async call(t,e,i,s){const n=this.hass;if(this.admin&&n?.callService&&!this._pending.has(t)){this._pending=new Set(this._pending).add(t),this._error="";try{await n.callService(e,i,s)}catch(t){this._error=function(t){return"object"==typeof t&&null!==t&&"code"in t&&"not_loaded"===t.code}(t)?"The home is reloading, try again in a moment":function(t){const e="object"==typeof t&&null!==t&&"message"in t?String(t.message):"string"==typeof t?t:"";return""===e?"The change failed":e}(t)}finally{const e=new Set(this._pending);e.delete(t),this._pending=e}}}toggle(t,e,i){e&&this.call(t,"switch",i?"turn_off":"turn_on",{entity_id:e})}switchRow(t,e,i){if(!i)return W;const s="on"===$t(this.hass,i)?.state;return F`<div class="nrow"><span>${t}</span>${ut({label:t,on:s,disabled:!this.admin||this._pending.has(e),onToggle:()=>this.toggle(e,i,s)})}</div>`}press(t){this._menu=!1,this.call(t,"button","press",{entity_id:t})}numberCell(t,e,i,s={}){const n=this.hass,o=$t(n,e),r=xt(n,e),a={label:t,value:void 0===r?gt:i(r),overridden:!0===o?.attributes.overridden,...s};return this.admin&&e&&void 0!==o&&void 0!==r&&(a.stepper={pending:this._pending.has(e),onStep:t=>{const i=bt(o.attributes.step)??1,s=bt(o.attributes.min)??-1/0,n=bt(o.attributes.max)??1/0,a=function(t,e,i,s,n){if(!Number.isFinite(t)||!Number.isFinite(e)||e<=0)return null;const o=Number.isFinite(i)?i:-1/0,r=Number.isFinite(s)?s:1/0,a=Math.round(1e6*(t+n*e))/1e6;return Math.min(r,Math.max(o,a))}(r,i,s,n,t);null!==a&&this.call(e,"number","set_value",{entity_id:e,value:a})}}),a}comfortCells(t,e){const i=this.hass,s=t,n=t=>At(t);return[this.numberCell("Max",s.max_temp,n),this.numberCell("Awake min",s.min_temp_awake,n),this.numberCell("Asleep min",s.min_temp_asleep,n),this.numberCell("Humidity",s.humidity_goal,t=>`${wt(t,0)}%`),{label:"Sleep",value:`${St(i,s.sleep_start)}-${St(i,s.sleep_end)}`,onOpen:this.admin?e:void 0},{label:"Away",value:((t,e)=>`${void 0===t?gt:wt(t,0)}-${void 0===e?gt:wt(e,0)}${ft}`)(xt(i,s.unocc_min_temp),xt(i,s.unocc_max_temp)),onOpen:this.admin?e:void 0}]}emit(t,e){this.dispatchEvent(new CustomEvent(t,{detail:e,bubbles:!0,composed:!0}))}message(t){return F`<div class="card"><div class="message">${t}</div></div>`}render(){return this.hass&&"loading"!==this._status?"failed"===this._status?this.message("Comfort Optimizer is not reachable right now"):"invalid"!==this._status&&this._entry?this.renderCard(this._entry):this.message("This home could not be loaded; check its settings"):F`<div class="card"><div class="message">Loading</div></div>`}}const Mt=B`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M3 17.25V21h3.75L17.8 9.94l-3.75-3.75L3 17.25zM20.7 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z"/></svg>`,Ot=B`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M12 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm0 2a2 2 0 1 0 0 4 2 2 0 0 0 0-4zm0 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/></svg>`,Pt={sensor:"price sensor",schedule:"price schedule",flat:"flat rate"};function Nt(t,e,i){return null==t||!Number.isFinite(t)||null==e||!Number.isFinite(e)||null==i||!Number.isFinite(i)||i<=e?null:function(t,e,i){return Math.min(100,Math.max(0,(t-e)/(i-e)*100))}(t,e,i)}const Ut=330;function Tt(t){return"number"==typeof t&&Number.isFinite(t)}function Rt(t){const e=function(t){const e=t.map(t=>t.price).filter(Tt).sort((t,e)=>t-e);if(0===e.length)return null;const i=Math.floor(e.length/2);return e.length%2==1?e[i]:(e[i-1]+e[i])/2}(t),i=[];return null===e||t.forEach((t,s)=>{if(Tt(t.price)&&t.price>e){const t=i[i.length-1];t&&t.end===s?t.end=s+1:i.push({start:s,end:s+1})}}),i}function Ht(t){const e=Date.parse(t[0].t),i=t.length>1?Date.parse(t[1].t):NaN,s=Number.isFinite(e)&&Number.isFinite(i)?(i-e)/36e5:.25;return s>0?s*t.length:0}const Lt=[{tag:"comfort-optimizer-home-card",name:"Comfort Optimizer home",element:class extends zt{_edit(t){this.emit(ct,{entry_id:this._config.entry_id,zone_id:null,...t?{section:t}:{}})}_delivery(t){const{notify_mode:e,notify_script:i,notify_services:s}=t.home;return"services"===e&&Array.isArray(s)&&s.length>0?` - via ${s.length} notify service${1===s.length?"":"s"}`:"string"==typeof i&&""!==i?` - via ${i}`:""}renderCard(t){const e=this.hass,i=t.home_entities,s=yt(e,i.enabled),n=t.zones.length,o=[void 0===s?gt:"on"===s?"Running":"Paused",Pt[String(t.home.price_mode)]??"price",`${n} zone${1===n?"":"s"}`].join(" - "),r=yt(e,i.windows_open),a=(t,e,i=!1)=>F`<div><div class="muted">${t}</div><div class="n ${i?"good":""}">${e}</div></div>`,d=(t,i)=>F`<div class="cell"><div class="k">${t}</div><div class="v">${St(e,i)}</div></div>`;return F`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${t.title}</div>
                    ${i.enabled?ut({label:"Enabled",on:"on"===s,disabled:!this.admin||this._pending.has("enabled"),onToggle:()=>this.toggle("enabled",i.enabled,"on"===s)}):W}
                    ${this.admin?F`<button type="button" class="ib" aria-label="Edit home"
                                @click=${()=>this._edit()}>${Mt}</button>`:W}
                </div>
                <div class="muted" style="margin-top:4px;">${o}</div>
                <div class="stat">
                    ${a("Cost today",Et(e,i.cost_today))}
                    ${a("Est. saved",Et(e,i.saved_today),!0)}
                    ${a("Windows",void 0===r?gt:"on"===r?"Open":"Closed")}
                </div>
                <div class="sect">Notifications${this._delivery(t)}</div>
                <div style="margin-top:6px;">
                    ${this.switchRow("Window suggestions","window_suggestions",i.window_suggestions)}
                </div>
                <div class="grid2">${d("Quiet from",i.quiet_start)}${d("Quiet until",i.quiet_end)}</div>
                <div class="sect">Home comfort defaults</div>
                ${_t(this.comfortCells(i,()=>this._edit("comfort")))}
                ${this._error?F`<div class="error" role="alert">${this._error}</div>`:W}
            </div>
        `}}},{tag:"comfort-optimizer-zone-card",name:"Comfort Optimizer zone",element:class extends zt{constructor(){super(...arguments),this._onOutsideClick=t=>{this._menu&&!t.composedPath().includes(this)&&this._closeMenu(!1)},this._onKeydown=t=>{this._menu&&"Escape"===t.key&&this._closeMenu(!0)}}connectedCallback(){super.connectedCallback(),document.addEventListener("click",this._onOutsideClick),document.addEventListener("keydown",this._onKeydown)}disconnectedCallback(){super.disconnectedCallback(),document.removeEventListener("click",this._onOutsideClick),document.removeEventListener("keydown",this._onKeydown)}_trigger(){return this.shadowRoot?.querySelector('[aria-label="More actions"]')??null}_closeMenu(t){this._menu=!1,t&&this.updateComplete.then(()=>this._trigger()?.focus())}_items(){return[...this.shadowRoot?.querySelectorAll("[role=menuitem]")??[]]}_toggleMenu(){this._menu=!this._menu,this._menu&&this.updateComplete.then(()=>this._items()[0]?.focus())}_onMenuKey(t){if("ArrowDown"!==t.key&&"ArrowUp"!==t.key)return;t.preventDefault();const e=this._items(),i=e.indexOf(t.target),s="ArrowDown"===t.key?i+1:i-1;e[(s+e.length)%e.length]?.focus()}_onMenuFocusOut(t){const e=t.relatedTarget;null===e||this.shadowRoot?.querySelector(".menu")?.contains(e)||e===this._trigger()||(this._menu=!1)}_zone(t){return t.zones.find(t=>t.zone_id===this._config?.zone_id)}_edit(t,e){this.emit(ct,{entry_id:this._config.entry_id,zone_id:t,...e?{section:e}:{}})}renderCard(t){const e=this.hass,i=this._zone(t);if(!i)return this.message("This zone was not found");const s=i.entities,n=t.unit,o=function(t,e,i){const s=[];for(const n of Array.isArray(e)?e:[]){const e=$t(t,String(n)),o=bt(e?.state);void 0!==e&&void 0!==o&&s.push(Ct(o,e.attributes.unit_of_measurement,i))}return 0===s.length?void 0:s.reduce((t,e)=>t+e,0)/s.length}(e,i.data.temp_sensors,n),r=function(t,e){const i=[];for(const s of Array.isArray(e)?e:[]){const e=xt(t,String(s));void 0!==e&&i.push(e)}return 0===i.length?void 0:i.reduce((t,e)=>t+e,0)/i.length}(e,i.data.humidity_sensors),a=function(t,e,i){if("string"!=typeof e)return;const s=$t(t,e),n=bt(s?.attributes.temperature);return void 0===s||void 0===n?void 0:Ct(n,s.attributes.temperature_unit,i)}(e,t.home.weather,n),d=xt(e,s.target_low),l=xt(e,s.target_high),c=xt(e,s.unocc_min_temp)??(void 0===d?void 0:d-4),h=xt(e,s.unocc_max_temp)??(void 0===l?void 0:l+4),p=yt(e,s.reason),u=(m=$t(e,s.status)?.attributes.plan,Array.isArray(m)?m.filter(t=>"object"==typeof t&&null!==t):[]);var m;const _=[{id:s.reset_overrides,text:"Reset to home values"},{id:s.relearn_baseline,text:"Re-learn baseline"}].filter(t=>t.id),f=(t,e,i=!1)=>F`<div><div class="muted">${t}</div><div class="n ${i?"good":""}">${e}</div></div>`,g=xt(e,s.minutes_outside_today),v=this.comfortCells(s,()=>this._edit(i.zone_id,"comfort"));return F`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${i.title}</div>
                    ${function(t,e){return"on"===$t(t,e)?.state}(e,s.shadow_mode)?F`<span class="chip">Shadow</span>`:W}
                    ${this.admin?F`<button type="button" class="ib" aria-label="Edit zone"
                                @click=${()=>this._edit(i.zone_id)}>${Mt}</button>`:W}
                    ${this.admin&&_.length>0?F`<button type="button" class="ib" aria-label="More actions"
                                aria-haspopup="menu" aria-expanded=${this._menu?"true":"false"}
                                @click=${()=>this._toggleMenu()}>${Ot}</button>`:W}
                </div>
                ${this._menu&&this.admin?F`<div class="menu" role="menu" @keydown=${t=>this._onMenuKey(t)} @focusout=${t=>this._onMenuFocusOut(t)}>
                          ${_.map(t=>F`<button type="button" role="menuitem"
                              ?disabled=${this._pending.has(t.id)}
                              @click=${()=>{this.press(t.id),this._closeMenu(!0)}}>${t.text}</button>`)}
                      </div>`:W}
                <div class="hrow" style="margin-top:12px; align-items:flex-end;">
                    <div class="big">${At(o)}</div>
                    <div class="muted" style="margin-bottom:4px;">
                        ${void 0===r?gt:`${Math.round(r)}%`} RH${void 0===a?W:` - outside ${wt(a,0)}${ft}`}
                    </div>
                </div>
                ${function({indoor:t,low:e,high:i,scaleMin:s,scaleMax:n}){const o=Nt(t,s,n),r=Nt(e,s,n),a=Nt(i,s,n),d=t=>void 0===t?"--":wt(t);return F`
        <div class="bar">
            ${null!==r&&null!==a?F`<div class="band" style="left:${r}%; right:${100-a}%"></div>`:W}
            ${null!==o?F`<div class="mark" style="left:${o}%"></div>`:W}
        </div>
        <div class="scale">
            <span>${d(s)}</span><span>${d(e)}</span>
            <span>${d(i)}</span><span>${d(n)}</span>
        </div>
    `}({indoor:o,low:d,high:l,scaleMin:c,scaleMax:h})}
                ${p?F`<div class="reason">${p}</div>`:W}
                <div class="sect">${function(t){const e=0===t.length?36:Math.round(Ht(t));return`Next ${e>0?e:36} hours`}(u)}</div>
                ${function(t){if(0===t.length)return F`<div class="muted empty">No plan yet</div>`;const e=t.length,i=t=>1===e?6:6+t/(e-1)*318,s=1===e?Ut:318/(e-1),n=t.flatMap(t=>[t.low,t.high,t.t_pred]).filter(Tt),o=n.length?Math.min(...n):0,r=(n.length?Math.max(...n):1)-o||1,a=t=>56-(t-o)/r*52,d=t=>Math.round(10*t)/10,l=Rt(t).map(({start:t,end:e})=>B`<rect class="shade" x=${d(Math.max(0,i(t)-s/2))}
            y="0" width=${d(Math.min(Ut,i(e-1)+s/2)-Math.max(0,i(t)-s/2))}
            height=${60}></rect>`),c=[];let h=[];const p=()=>{if(h.length>0){const e=h.map(e=>`${d(i(e))} ${d(a(t[e].high))}`),s=[...h].reverse().map(e=>`${d(i(e))} ${d(a(t[e].low))}`);c.push(B`<path class="tband" d=${`M${e.join(" L")} L${s.join(" L")} Z`}></path>`)}h=[]};t.forEach((t,e)=>{Tt(t.low)&&Tt(t.high)?h.push(e):p()}),p();let u="",m=!1;t.forEach((t,e)=>{Tt(t.t_pred)?(u+=`${m?"L":"M"}${d(i(e))} ${d(a(t.t_pred))} `,m=!0):m=!1});const _=t[0],f=Ht(t),g=t=>`${Math.round(f*t)}h`;return F`
        <svg class="spark" viewBox="0 0 ${Ut} ${60}" width="100%" role="img" aria-label="Planned indoor temperature">
            ${l}${c}
            ${u?B`<path class="line" d=${u.trim()}></path>`:""}
            ${Tt(_.t_pred)?B`<circle class="now" cx=${d(i(0))} cy=${d(a(_.t_pred))} r="3"></circle>`:""}
        </svg>
        <div class="scale">
            <span>now</span><span>${g(1/3)}</span><span>${g(2/3)}</span><span>${g(1)}</span>
        </div>
    `}(u)}
                <div class="sect">Comfort settings</div>
                ${_t(v)}
                <div style="margin-top:6px;">
                    ${this.switchRow("Comfort alerts","comfort_alerts",s.comfort_alerts)}
                </div>
                ${this._error?F`<div class="error" role="alert">${this._error}</div>`:W}
                <div class="stat">
                    ${f("Cost today",Et(e,s.cost_today))}
                    ${f("Est. saved",Et(e,s.saved_today),!0)}
                    ${f("Minutes outside",void 0===g?gt:wt(g,0))}
                </div>
            </div>
        `}}},{tag:"comfort-optimizer-add-zone-card",name:"Comfort Optimizer add zone",element:class extends zt{getCardSize(){return 1}renderCard(t){return this.admin?F`<button type="button" class="add" @click=${()=>this.emit("comfort-optimizer-add-zone",{entry_id:this._config.entry_id})}
        >+ Add zone</button>`:F``}}}];function jt(t){return{type:"grid",cards:[t]}}class Dt extends HTMLElement{static async generate(t,e){const{entries:i}=await pt(e),s=!0===e.user?.is_admin,n=[];for(const t of i.filter(lt)){n.push(jt({type:"custom:comfort-optimizer-home-card",entry_id:t.entry_id}));for(const e of t.zones)n.push(jt({type:"custom:comfort-optimizer-zone-card",entry_id:t.entry_id,zone_id:e.zone_id}));s&&n.push(jt({type:"custom:comfort-optimizer-add-zone-card",entry_id:t.entry_id}))}return 0===n.length&&n.push(jt({type:"markdown",content:"# Comfort Optimizer is not set up\n\nAdd the Comfort Optimizer integration under Settings, Devices & services, then reload this dashboard."})),{title:"Comfort Optimizer",views:[{type:"sections",title:"Comfort Optimizer",path:"comfort-optimizer",max_columns:2,sections:n}]}}}const qt="ll-strategy-dashboard-comfort-optimizer",Ft="comfort-optimizer";customElements.get(qt)||customElements.define(qt,Dt),window.customCards=window.customCards||[];for(const{tag:t,name:e,element:i}of Lt)customElements.get(t)||customElements.define(t,i),window.customCards.some(e=>e.type===t)||window.customCards.push({type:t,name:e});window.customStrategies=window.customStrategies||[],window.customStrategies.some(t=>t.type===Ft)||window.customStrategies.push({description:"Controls and zones of your Comfort Optimizer homes.",documentationURL:"https://github.com/zybron/ha-comfort-optimizer",name:"Comfort Optimizer",strategyType:"dashboard",type:Ft});
