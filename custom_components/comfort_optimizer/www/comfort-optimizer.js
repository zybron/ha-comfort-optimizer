const t=globalThis,e=t.ShadowRoot&&(void 0===t.ShadyCSS||t.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,i=Symbol(),s=new WeakMap;let n=class{constructor(t,e,s){if(this._$cssResult$=!0,s!==i)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=t,this.t=e}get styleSheet(){let t=this.o;const i=this.t;if(e&&void 0===t){const e=void 0!==i&&1===i.length;e&&(t=s.get(i)),void 0===t&&((this.o=t=new CSSStyleSheet).replaceSync(this.cssText),e&&s.set(i,t))}return t}toString(){return this.cssText}};const o=(t,...e)=>{const s=1===t.length?t[0]:e.reduce((e,i,s)=>e+(t=>{if(!0===t._$cssResult$)return t.cssText;if("number"==typeof t)return t;throw Error("Value passed to 'css' function must be a 'css' function result: "+t+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+t[s+1],t[0]);return new n(s,t,i)},r=e?t=>t:t=>t instanceof CSSStyleSheet?(t=>{let e="";for(const i of t.cssRules)e+=i.cssText;return(t=>new n("string"==typeof t?t:t+"",void 0,i))(e)})(t):t,{is:a,defineProperty:d,getOwnPropertyDescriptor:l,getOwnPropertyNames:c,getOwnPropertySymbols:h,getPrototypeOf:p}=Object,u=globalThis,m=u.trustedTypes,_=m?m.emptyScript:"",f=u.reactiveElementPolyfillSupport,v=(t,e)=>t,y={toAttribute(t,e){switch(e){case Boolean:t=t?_:null;break;case Object:case Array:t=null==t?t:JSON.stringify(t)}return t},fromAttribute(t,e){let i=t;switch(e){case Boolean:i=null!==t;break;case Number:i=null===t?null:Number(t);break;case Object:case Array:try{i=JSON.parse(t)}catch(t){i=null}}return i}},g=(t,e)=>!a(t,e),b={attribute:!0,type:String,converter:y,reflect:!1,useDefault:!1,hasChanged:g};Symbol.metadata??=Symbol("metadata"),u.litPropertyMetadata??=new WeakMap;let $=class extends HTMLElement{static addInitializer(t){this._$Ei(),(this.l??=[]).push(t)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(t,e=b){if(e.state&&(e.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(t)&&((e=Object.create(e)).wrapped=!0),this.elementProperties.set(t,e),!e.noAccessor){const i=Symbol(),s=this.getPropertyDescriptor(t,i,e);void 0!==s&&d(this.prototype,t,s)}}static getPropertyDescriptor(t,e,i){const{get:s,set:n}=l(this.prototype,t)??{get(){return this[e]},set(t){this[e]=t}};return{get:s,set(e){const o=s?.call(this);n?.call(this,e),this.requestUpdate(t,o,i)},configurable:!0,enumerable:!0}}static getPropertyOptions(t){return this.elementProperties.get(t)??b}static _$Ei(){if(this.hasOwnProperty(v("elementProperties")))return;const t=p(this);t.finalize(),void 0!==t.l&&(this.l=[...t.l]),this.elementProperties=new Map(t.elementProperties)}static finalize(){if(this.hasOwnProperty(v("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(v("properties"))){const t=this.properties,e=[...c(t),...h(t)];for(const i of e)this.createProperty(i,t[i])}const t=this[Symbol.metadata];if(null!==t){const e=litPropertyMetadata.get(t);if(void 0!==e)for(const[t,i]of e)this.elementProperties.set(t,i)}this._$Eh=new Map;for(const[t,e]of this.elementProperties){const i=this._$Eu(t,e);void 0!==i&&this._$Eh.set(i,t)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(t){const e=[];if(Array.isArray(t)){const i=new Set(t.flat(1/0).reverse());for(const t of i)e.unshift(r(t))}else void 0!==t&&e.push(r(t));return e}static _$Eu(t,e){const i=e.attribute;return!1===i?void 0:"string"==typeof i?i:"string"==typeof t?t.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(t=>this.enableUpdating=t),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(t=>t(this))}addController(t){(this._$EO??=new Set).add(t),void 0!==this.renderRoot&&this.isConnected&&t.hostConnected?.()}removeController(t){this._$EO?.delete(t)}_$E_(){const t=new Map,e=this.constructor.elementProperties;for(const i of e.keys())this.hasOwnProperty(i)&&(t.set(i,this[i]),delete this[i]);t.size>0&&(this._$Ep=t)}createRenderRoot(){const i=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return((i,s)=>{if(e)i.adoptedStyleSheets=s.map(t=>t instanceof CSSStyleSheet?t:t.styleSheet);else for(const e of s){const s=document.createElement("style"),n=t.litNonce;void 0!==n&&s.setAttribute("nonce",n),s.textContent=e.cssText,i.appendChild(s)}})(i,this.constructor.elementStyles),i}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(t=>t.hostConnected?.())}enableUpdating(t){}disconnectedCallback(){this._$EO?.forEach(t=>t.hostDisconnected?.())}attributeChangedCallback(t,e,i){this._$AK(t,i)}_$ET(t,e){const i=this.constructor.elementProperties.get(t),s=this.constructor._$Eu(t,i);if(void 0!==s&&!0===i.reflect){const n=(void 0!==i.converter?.toAttribute?i.converter:y).toAttribute(e,i.type);this._$Em=t,null==n?this.removeAttribute(s):this.setAttribute(s,n),this._$Em=null}}_$AK(t,e){const i=this.constructor,s=i._$Eh.get(t);if(void 0!==s&&this._$Em!==s){const t=i.getPropertyOptions(s),n="function"==typeof t.converter?{fromAttribute:t.converter}:void 0!==t.converter?.fromAttribute?t.converter:y;this._$Em=s;const o=n.fromAttribute(e,t.type);this[s]=o??this._$Ej?.get(s)??o,this._$Em=null}}requestUpdate(t,e,i,s=!1,n){if(void 0!==t){const o=this.constructor;if(!1===s&&(n=this[t]),i??=o.getPropertyOptions(t),!((i.hasChanged??g)(n,e)||i.useDefault&&i.reflect&&n===this._$Ej?.get(t)&&!this.hasAttribute(o._$Eu(t,i))))return;this.C(t,e,i)}!1===this.isUpdatePending&&(this._$ES=this._$EP())}C(t,e,{useDefault:i,reflect:s,wrapped:n},o){i&&!(this._$Ej??=new Map).has(t)&&(this._$Ej.set(t,o??e??this[t]),!0!==n||void 0!==o)||(this._$AL.has(t)||(this.hasUpdated||i||(e=void 0),this._$AL.set(t,e)),!0===s&&this._$Em!==t&&(this._$Eq??=new Set).add(t))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(t){Promise.reject(t)}const t=this.scheduleUpdate();return null!=t&&await t,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(const[t,e]of this._$Ep)this[t]=e;this._$Ep=void 0}const t=this.constructor.elementProperties;if(t.size>0)for(const[e,i]of t){const{wrapped:t}=i,s=this[e];!0!==t||this._$AL.has(e)||void 0===s||this.C(e,void 0,i,s)}}let t=!1;const e=this._$AL;try{t=this.shouldUpdate(e),t?(this.willUpdate(e),this._$EO?.forEach(t=>t.hostUpdate?.()),this.update(e)):this._$EM()}catch(e){throw t=!1,this._$EM(),e}t&&this._$AE(e)}willUpdate(t){}_$AE(t){this._$EO?.forEach(t=>t.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(t)),this.updated(t)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(t){return!0}update(t){this._$Eq&&=this._$Eq.forEach(t=>this._$ET(t,this[t])),this._$EM()}updated(t){}firstUpdated(t){}};$.elementStyles=[],$.shadowRootOptions={mode:"open"},$[v("elementProperties")]=new Map,$[v("finalized")]=new Map,f?.({ReactiveElement:$}),(u.reactiveElementVersions??=[]).push("2.1.2");const x=globalThis,w=t=>t,k=x.trustedTypes,A=k?k.createPolicy("lit-html",{createHTML:t=>t}):void 0,z="$lit$",C=`lit$${Math.random().toFixed(9).slice(2)}$`,S="?"+C,E=`<${S}>`,O=document,M=()=>O.createComment(""),F=t=>null===t||"object"!=typeof t&&"function"!=typeof t,N=Array.isArray,P="[ \t\n\f\r]",R=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,T=/-->/g,U=/>/g,q=RegExp(`>|${P}(?:([^\\s"'>=/]+)(${P}*=${P}*(?:[^ \t\n\f\r"'\`<>=]|("|')|))|$)`,"g"),H=/'/g,L=/"/g,j=/^(?:script|style|textarea|title)$/i,D=t=>(e,...i)=>({_$litType$:t,strings:e,values:i}),I=D(1),W=D(2),B=Symbol.for("lit-noChange"),V=Symbol.for("lit-nothing"),K=new WeakMap,J=O.createTreeWalker(O,129);function Z(t,e){if(!N(t)||!t.hasOwnProperty("raw"))throw Error("invalid template strings array");return void 0!==A?A.createHTML(e):e}const Q=(t,e)=>{const i=t.length-1,s=[];let n,o=2===e?"<svg>":3===e?"<math>":"",r=R;for(let e=0;e<i;e++){const i=t[e];let a,d,l=-1,c=0;for(;c<i.length&&(r.lastIndex=c,d=r.exec(i),null!==d);)c=r.lastIndex,r===R?"!--"===d[1]?r=T:void 0!==d[1]?r=U:void 0!==d[2]?(j.test(d[2])&&(n=RegExp("</"+d[2],"g")),r=q):void 0!==d[3]&&(r=q):r===q?">"===d[0]?(r=n??R,l=-1):void 0===d[1]?l=-2:(l=r.lastIndex-d[2].length,a=d[1],r=void 0===d[3]?q:'"'===d[3]?L:H):r===L||r===H?r=q:r===T||r===U?r=R:(r=q,n=void 0);const h=r===q&&t[e+1].startsWith("/>")?" ":"";o+=r===R?i+E:l>=0?(s.push(a),i.slice(0,l)+z+i.slice(l)+C+h):i+C+(-2===l?e:h)}return[Z(t,o+(t[i]||"<?>")+(2===e?"</svg>":3===e?"</math>":"")),s]};class G{constructor({strings:t,_$litType$:e},i){let s;this.parts=[];let n=0,o=0;const r=t.length-1,a=this.parts,[d,l]=Q(t,e);if(this.el=G.createElement(d,i),J.currentNode=this.el.content,2===e||3===e){const t=this.el.content.firstChild;t.replaceWith(...t.childNodes)}for(;null!==(s=J.nextNode())&&a.length<r;){if(1===s.nodeType){if(s.hasAttributes())for(const t of s.getAttributeNames())if(t.endsWith(z)){const e=l[o++],i=s.getAttribute(t).split(C),r=/([.?@])?(.*)/.exec(e);a.push({type:1,index:n,name:r[2],strings:i,ctor:"."===r[1]?it:"?"===r[1]?st:"@"===r[1]?nt:et}),s.removeAttribute(t)}else t.startsWith(C)&&(a.push({type:6,index:n}),s.removeAttribute(t));if(j.test(s.tagName)){const t=s.textContent.split(C),e=t.length-1;if(e>0){s.textContent=k?k.emptyScript:"";for(let i=0;i<e;i++)s.append(t[i],M()),J.nextNode(),a.push({type:2,index:++n});s.append(t[e],M())}}}else if(8===s.nodeType)if(s.data===S)a.push({type:2,index:n});else{let t=-1;for(;-1!==(t=s.data.indexOf(C,t+1));)a.push({type:7,index:n}),t+=C.length-1}n++}}static createElement(t,e){const i=O.createElement("template");return i.innerHTML=t,i}}function X(t,e,i=t,s){if(e===B)return e;let n=void 0!==s?i._$Co?.[s]:i._$Cl;const o=F(e)?void 0:e._$litDirective$;return n?.constructor!==o&&(n?._$AO?.(!1),void 0===o?n=void 0:(n=new o(t),n._$AT(t,i,s)),void 0!==s?(i._$Co??=[])[s]=n:i._$Cl=n),void 0!==n&&(e=X(t,n._$AS(t,e.values),n,s)),e}class Y{constructor(t,e){this._$AV=[],this._$AN=void 0,this._$AD=t,this._$AM=e}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(t){const{el:{content:e},parts:i}=this._$AD,s=(t?.creationScope??O).importNode(e,!0);J.currentNode=s;let n=J.nextNode(),o=0,r=0,a=i[0];for(;void 0!==a;){if(o===a.index){let e;2===a.type?e=new tt(n,n.nextSibling,this,t):1===a.type?e=new a.ctor(n,a.name,a.strings,this,t):6===a.type&&(e=new ot(n,this,t)),this._$AV.push(e),a=i[++r]}o!==a?.index&&(n=J.nextNode(),o++)}return J.currentNode=O,s}p(t){let e=0;for(const i of this._$AV)void 0!==i&&(void 0!==i.strings?(i._$AI(t,i,e),e+=i.strings.length-2):i._$AI(t[e])),e++}}class tt{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(t,e,i,s){this.type=2,this._$AH=V,this._$AN=void 0,this._$AA=t,this._$AB=e,this._$AM=i,this.options=s,this._$Cv=s?.isConnected??!0}get parentNode(){let t=this._$AA.parentNode;const e=this._$AM;return void 0!==e&&11===t?.nodeType&&(t=e.parentNode),t}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(t,e=this){t=X(this,t,e),F(t)?t===V||null==t||""===t?(this._$AH!==V&&this._$AR(),this._$AH=V):t!==this._$AH&&t!==B&&this._(t):void 0!==t._$litType$?this.$(t):void 0!==t.nodeType?this.T(t):(t=>N(t)||"function"==typeof t?.[Symbol.iterator])(t)?this.k(t):this._(t)}O(t){return this._$AA.parentNode.insertBefore(t,this._$AB)}T(t){this._$AH!==t&&(this._$AR(),this._$AH=this.O(t))}_(t){this._$AH!==V&&F(this._$AH)?this._$AA.nextSibling.data=t:this.T(O.createTextNode(t)),this._$AH=t}$(t){const{values:e,_$litType$:i}=t,s="number"==typeof i?this._$AC(t):(void 0===i.el&&(i.el=G.createElement(Z(i.h,i.h[0]),this.options)),i);if(this._$AH?._$AD===s)this._$AH.p(e);else{const t=new Y(s,this),i=t.u(this.options);t.p(e),this.T(i),this._$AH=t}}_$AC(t){let e=K.get(t.strings);return void 0===e&&K.set(t.strings,e=new G(t)),e}k(t){N(this._$AH)||(this._$AH=[],this._$AR());const e=this._$AH;let i,s=0;for(const n of t)s===e.length?e.push(i=new tt(this.O(M()),this.O(M()),this,this.options)):i=e[s],i._$AI(n),s++;s<e.length&&(this._$AR(i&&i._$AB.nextSibling,s),e.length=s)}_$AR(t=this._$AA.nextSibling,e){for(this._$AP?.(!1,!0,e);t!==this._$AB;){const e=w(t).nextSibling;w(t).remove(),t=e}}setConnected(t){void 0===this._$AM&&(this._$Cv=t,this._$AP?.(t))}}let et=class{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(t,e,i,s,n){this.type=1,this._$AH=V,this._$AN=void 0,this.element=t,this.name=e,this._$AM=s,this.options=n,i.length>2||""!==i[0]||""!==i[1]?(this._$AH=Array(i.length-1).fill(new String),this.strings=i):this._$AH=V}_$AI(t,e=this,i,s){const n=this.strings;let o=!1;if(void 0===n)t=X(this,t,e,0),o=!F(t)||t!==this._$AH&&t!==B,o&&(this._$AH=t);else{const s=t;let r,a;for(t=n[0],r=0;r<n.length-1;r++)a=X(this,s[i+r],e,r),a===B&&(a=this._$AH[r]),o||=!F(a)||a!==this._$AH[r],a===V?t=V:t!==V&&(t+=(a??"")+n[r+1]),this._$AH[r]=a}o&&!s&&this.j(t)}j(t){t===V?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,t??"")}};class it extends et{constructor(){super(...arguments),this.type=3}j(t){this.element[this.name]=t===V?void 0:t}}class st extends et{constructor(){super(...arguments),this.type=4}j(t){this.element.toggleAttribute(this.name,!!t&&t!==V)}}class nt extends et{constructor(t,e,i,s,n){super(t,e,i,s,n),this.type=5}_$AI(t,e=this){if((t=X(this,t,e,0)??V)===B)return;const i=this._$AH,s=t===V&&i!==V||t.capture!==i.capture||t.once!==i.once||t.passive!==i.passive,n=t!==V&&(i===V||s);s&&this.element.removeEventListener(this.name,this,i),n&&this.element.addEventListener(this.name,this,t),this._$AH=t}handleEvent(t){"function"==typeof this._$AH?this._$AH.call(this.options?.host??this.element,t):this._$AH.handleEvent(t)}}class ot{constructor(t,e,i){this.element=t,this.type=6,this._$AN=void 0,this._$AM=e,this.options=i}get _$AU(){return this._$AM._$AU}_$AI(t){X(this,t)}}const rt=x.litHtmlPolyfillSupport;rt?.(G,tt),(x.litHtmlVersions??=[]).push("3.3.3");const at=globalThis;class dt extends ${constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){const t=super.createRenderRoot();return this.renderOptions.renderBefore??=t.firstChild,t}update(t){const e=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(t),this._$Do=((t,e,i)=>{const s=i?.renderBefore??e;let n=s._$litPart$;if(void 0===n){const t=i?.renderBefore??null;s._$litPart$=n=new tt(e.insertBefore(M(),t),t,void 0,i??{})}return n._$AI(t),n})(e,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return B}}dt._$litElement$=!0,dt.finalized=!0,at.litElementHydrateSupport?.({LitElement:dt});const lt=at.litElementPolyfillSupport;function ct(t){return!("error"in t)&&Array.isArray(t.zones)}lt?.({LitElement:dt}),(at.litElementVersions??=[]).push("4.2.2");const ht="comfort-optimizer-edit",pt="comfort-optimizer-add-zone",ut="comfort-optimizer-refresh",mt="comfort_optimizer";function _t(t,e){return t.callWS({type:`${mt}/get`,...void 0===e?{}:{entry_id:e}})}const ft="ha-entity-picker";async function vt(){if(customElements.get(ft))return!0;const t=window.loadCardHelpers;if(!t)return!1;try{const e=(await t()).createCardElement({entities:[],type:"entities"});await(e.constructor.getConfigElement?.())}catch(t){console.warn("comfort_optimizer: could not load ha-entity-picker",t)}return Boolean(customElements.get(ft))}function yt(t,e){customElements.get(t)||customElements.define(t,e)}const gt="°",bt="--",$t=new Set(["unavailable","unknown",""]);function xt(t,e){if(!e)return;const i=t.states?.[e];return void 0===i||$t.has(i.state)?void 0:i}function wt(t,e){return xt(t,e)?.state}function kt(t){if(null==t||""===t||"boolean"==typeof t)return;const e=Number(t);return Number.isFinite(e)?e:void 0}function At(t,e){return kt(xt(t,e)?.state)}function zt(t,e=1){const i=10**e;return String(Math.round(t*i)/i)}function Ct(t,e=1){return void 0===t?bt:`${zt(t,e)}${gt}`}function St(t,e,i){const s=String(e??i).replace(gt,"").trim().toUpperCase();return s===i.toUpperCase()||"C"!==s&&"F"!==s?t:"C"===s?9*t/5+32:5*(t-32)/9}function Et(t,e){const i=xt(t,e),s=kt(i?.state);if(void 0===i||void 0===s)return bt;const n=String(i.attributes.unit_of_measurement??""),o=s.toFixed(2);return""===n?o:/^[A-Za-z]/.test(n)?`${o} ${n}`:`${n}${o}`}function Ot(t,e){const i=wt(t,e);return void 0===i?bt:i.slice(0,5)}const Mt=[{key:"max_temp",label:"Max",kind:"temp"},{key:"min_temp_awake",label:"Awake min",kind:"temp"},{key:"min_temp_asleep",label:"Asleep min",kind:"temp"},{key:"sleep_start",label:"Sleep start",kind:"time"},{key:"sleep_end",label:"Sleep end",kind:"time"},{key:"humidity_goal",label:"Humidity goal",kind:"humidity"},{key:"unocc_max_temp",label:"Away max",kind:"temp"},{key:"unocc_min_temp",label:"Away min",kind:"temp"},{key:"unocc_humidity_goal",label:"Away humidity goal",kind:"humidity"},{key:"precondition_limit",label:"Pre-conditioning limit",kind:"temp"},{key:"dehum_cool_floor",label:"Lowest temperature when cooling to dehumidify",kind:"temp"},{key:"dehum_max_overcool",label:"Most overcooling to dehumidify",kind:"delta"},{key:"quiet_start",label:"Quiet hours start",kind:"time",homeOnly:!0},{key:"quiet_end",label:"Quiet hours end",kind:"time",homeOnly:!0}],Ft=Mt.filter(t=>!t.homeOnly);function Nt(t,e){return null==e||""===e?null:"time"===t.kind?function(t){return"string"==typeof t?t.slice(0,5):""}(e):Number(e)}function Pt(t){return I`
        <button
            type="button"
            role="switch"
            class="switch ${t.on?"on":""}"
            aria-label=${t.label}
            aria-checked=${t.on?"true":"false"}
            ?disabled=${t.disabled}
            @click=${t.onToggle}
        ><span class="knob"></span></button>
    `}const Rt=o`
    * { box-sizing: border-box; }
    button {
        font: inherit; color: inherit; background: none; border: none; padding: 0; cursor: pointer;
    }
    button:disabled { cursor: default; opacity: 0.5; }
    button:focus-visible, a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    input, select {
        font: inherit; font-size: 14px; color: var(--primary-text-color); width: 100%;
        background: var(--card-background-color, #fff); padding: 6px 8px; margin-top: 4px;
        border: 1px solid var(--divider-color); border-radius: 6px;
    }
    input:focus, select:focus { outline: none; border-color: var(--primary-color); }
    input[type='checkbox'] { width: auto; margin: 0 8px 0 0; accent-color: var(--primary-color); }
    .muted { color: var(--secondary-text-color); font-size: 12px; }
    .note { color: var(--secondary-text-color); font-size: 11px; margin-top: 4px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
    .chip {
        display: inline-flex; align-items: center; gap: 6px; font-size: 13px; padding: 3px 4px 3px 10px;
        border-radius: 14px; background: var(--card-background-color, #fff);
        border: 1px solid var(--divider-color);
    }
    .chip button { width: 20px; height: 20px; border-radius: 50%; line-height: 1; color: var(--secondary-text-color); }
    .chip button:hover { background: var(--divider-color); }
`,Tt=o`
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
`,Ut=o`
    :host { display: contents; }
    .sect {
        font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
        color: var(--secondary-text-color); margin-top: 16px;
    }
    .field { background: var(--secondary-background-color); border-radius: 8px; padding: 8px 10px; margin-top: 8px; }
    .field > label, .field > .k { display: block; font-size: 11px; color: var(--secondary-text-color); }
    .field.inline { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .field .desc { color: var(--secondary-text-color); font-size: 11px; margin-top: 4px; }
    .ferr { color: var(--error-color); font-size: 12px; margin-top: 4px; }
    .field.invalid { box-shadow: inset 0 0 0 1px var(--error-color); }
    .checks label { display: flex; align-items: center; font-size: 14px; padding: 4px 0; color: var(--primary-text-color); }
    .banner {
        border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 13px;
        color: var(--error-color); background: color-mix(in srgb, var(--error-color) 12%, transparent);
    }
    .banner.info {
        color: var(--primary-text-color); background: color-mix(in srgb, var(--warning-color) 18%, transparent);
    }
    .ovr {
        display: flex; justify-content: space-between; align-items: center; gap: 10px;
        padding: 8px 0; border-top: 1px solid var(--divider-color); font-size: 13px;
    }
    .ovr:first-of-type { border-top: none; }
    .ovr { flex-wrap: wrap; }
    .ovr .ferr { flex-basis: 100%; margin-top: 0; }
    .ovr .val { display: flex; align-items: center; gap: 8px; justify-content: flex-end; }
    .ovr input { width: 96px; margin-top: 0; }
    .inh { color: var(--secondary-text-color); font-size: 12px; }
    .link { color: var(--primary-color); font-size: 12px; }
    .link.warn { color: var(--warning-color); }
    details { margin-top: 12px; }
    summary { cursor: pointer; font-size: 13px; color: var(--secondary-text-color); }
    .steps { display: flex; gap: 6px; margin-bottom: 10px; }
    .steps i { flex: 1; height: 3px; border-radius: 2px; background: var(--divider-color); }
    .steps i.on { background: var(--primary-color); }
    .btns { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .btns .end { display: flex; gap: 8px; margin-left: auto; }
    .btn { padding: 8px 16px; border-radius: 18px; font-size: 13px; }
    .primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
    .ghost { color: var(--primary-color); }
    .danger { color: var(--error-color); }
    .danger.solid { background: var(--error-color); color: var(--text-primary-color, #fff); }
    .confirm {
        border-radius: 8px; padding: 10px; margin-bottom: 10px; font-size: 13px;
        background: color-mix(in srgb, var(--error-color) 10%, transparent);
    }
    .rates { margin-top: 8px; }
    .rates a { color: var(--primary-color); }
`;let qt=0;class Ht extends dt{constructor(){super(...arguments),this.value="",this.multiple=!1,this.domains=[],this.picker=!1,this.label="",this._listId="co-entities-"+ ++qt,this._matches=(t,e)=>{if(!this.domains.includes(t.split(".")[0]))return!1;const i=e?.attributes.device_class;return!this.deviceClasses||this.deviceClasses.includes(String(i))}}static{this.styles=Rt}static{this.properties={hass:{attribute:!1},value:{attribute:!1},multiple:{type:Boolean},domains:{attribute:!1},deviceClasses:{attribute:!1},picker:{type:Boolean},label:{}}}_list(){return Array.isArray(this.value)?this.value:[]}_name(t){const e=this.hass?.states?.[t]?.attributes.friendly_name;return"string"==typeof e&&""!==e?e:t}_emit(t){this.dispatchEvent(new CustomEvent("entity-change",{detail:{value:t}}))}_picked(t){const e=t.trim();this.multiple?""===e||this._list().includes(e)||this._emit([...this._list(),e]):this._emit(e)}_renderPicker(){return I`<ha-entity-picker
            .hass=${this.hass}
            .value=${this.multiple?"":String(this.value??"")}
            .includeDomains=${this.domains}
            .entityFilter=${t=>this._matches(t.entity_id,t)}
            .label=${this.label}
            allow-custom-entity
            @value-changed=${t=>{t.stopPropagation(),this._picked(t.detail?.value??""),this.multiple&&(t.target.value="")}}
        ></ha-entity-picker>`}_renderPlain(){const t=this.hass?.states??{},e=Object.keys(t).filter(e=>this._matches(e,t[e])).sort();return I`
            <input
                type="text"
                list=${this._listId}
                aria-label=${this.label}
                autocomplete="off"
                spellcheck="false"
                placeholder="domain.entity_id"
                .value=${this.multiple?"":String(this.value??"")}
                @change=${t=>{const e=t.target;this._picked(e.value),this.multiple&&(e.value="")}}
            />
            <datalist id=${this._listId}>
                ${e.map(t=>I`<option value=${t}>${this._name(t)}</option>`)}
            </datalist>
            <div class="note">The entity search is not available here; type an entity id (suggestions appear as you type).</div>
        `}render(){const t=this.picker&&void 0!==customElements.get(ft),e=this._list();return I`
            ${this.multiple&&e.length>0?I`<div class="chips">${e.map(t=>I`<span class="chip" title=${t}>${this._name(t)}<button
                          type="button"
                          aria-label="Remove ${this._name(t)}"
                          @click=${()=>this._emit(e.filter(e=>e!==t))}
                      >&#x2715;</button></span>`)}</div>`:V}
            ${t?this._renderPicker():this._renderPlain()}
        `}}yt("comfort-optimizer-entity-input",Ht);const Lt=["options","config_subentries","exceptions"],jt=`component.${mt}`,Dt=new Map;function It(t){if("object"!=typeof t||null===t)return"";const e=t;return"string"==typeof e.translation_key?e.translation_key:"string"==typeof e.code&&"not_loaded"===e.code?e.code:""}function Wt(t){if("invalid_value"!==It(t))return;const e=Bt(t).field;return"string"==typeof e&&""!==e?e:void 0}function Bt(t){const e=t?.translation_placeholders;return"object"==typeof e&&null!==e?e:{}}async function Vt(t,e,i,s={}){const n=It(e),o=e?.message;if(""===n)return"string"==typeof o&&""!==o?o:"The change could not be saved";const r=await function(t){const e=t.language||"en";let i=Dt.get(e);return i||(i=Promise.all(Lt.map(i=>t.callWS({type:"frontend/get_translations",language:e,category:i,integration:[mt]}))).then(t=>Object.assign({},...t.map(t=>t?.resources??{})),()=>(Dt.delete(e),{})),Dt.set(e,i)),i}(t),a=r[`${jt}.${"zone"===i?"config_subentries.zone.error":"options.error"}.${n}`]??r[`${jt}.exceptions.${n}.message`]??r[`${jt}.options.error.${n}`];return void 0===a?`The change could not be saved (${n})`:function(t,e){return t.replace(/\{(\w+)\}/g,(t,i)=>e[i]??t)}(a,{...s,...Bt(e)})}const Kt="sheet-close",Jt=new Set(["ha-entity-picker","ha-combo-box","vaadin-combo-box-light","mwc-menu","ha-md-menu"]);function Zt(t){return t instanceof Element&&(Jt.has(t.localName)||"true"===t.getAttribute("aria-expanded"))}class Qt extends dt{constructor(){super(...arguments),this.heading="",this.busy=!1,this._opener=null,this._onKeydown=t=>{"Escape"!==t.key||t.defaultPrevented||t.composedPath().some(Zt)||this._close()}}static{this.properties={heading:{},busy:{type:Boolean}}}static{this.styles=o`
        :host {
            position: fixed; inset: 0; z-index: 100; display: flex; align-items: flex-end;
            justify-content: center; font-family: var(--ha-font-family-body, Roboto, sans-serif);
            color: var(--primary-text-color);
        }
        * { box-sizing: border-box; }
        .trap { position: absolute; width: 1px; height: 1px; overflow: hidden; }
        .backdrop { position: absolute; inset: 0; background: rgba(0, 0, 0, 0.5); }
        .panel {
            position: relative; display: flex; flex-direction: column; width: 100%; height: 100%;
            background: var(--card-background-color, #fff); outline: none;
        }
        .grab {
            width: 40px; height: 4px; border-radius: 2px; margin: 10px auto 0; flex: none;
            background: var(--divider-color);
        }
        header { display: flex; align-items: center; gap: 10px; padding: 10px 16px 0; flex: none; }
        h2 { font-size: 16px; font-weight: 500; margin: 0; flex: 1; }
        .close {
            width: 32px; height: 32px; border-radius: 50%; border: none; background: none;
            color: var(--secondary-text-color); cursor: pointer; font-size: 18px; line-height: 1;
        }
        .close:hover:not(:disabled) { background: var(--secondary-background-color); }
        .close:disabled { cursor: default; opacity: 0.4; }
        .close:focus-visible { outline: 2px solid var(--primary-color); }
        .body { flex: 1; overflow-y: auto; padding: 8px 16px 16px; }
        footer { flex: none; padding: 12px 16px calc(12px + env(safe-area-inset-bottom, 0px)); border-top: 1px solid var(--divider-color); }
        @media (min-width: 600px) {
            :host { align-items: center; }
            .panel {
                width: 560px; height: auto; max-height: 90vh; border-radius: 16px;
                box-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
            }
            .grab { display: none; }
            header { padding-top: 16px; }
        }
    `}connectedCallback(){super.connectedCallback(),document.addEventListener("keydown",this._onKeydown);const t=function(){let t=document.activeElement;for(;t?.shadowRoot?.activeElement;)t=t.shadowRoot.activeElement;return t}();this._opener=t&&t!==document.body?t:null}disconnectedCallback(){super.disconnectedCallback(),document.removeEventListener("keydown",this._onKeydown),this._opener?.isConnected&&this._opener.focus(),this._opener=null}firstUpdated(){this.shadowRoot?.querySelector(".panel")?.focus()}_footerButtons(){const t=this.shadowRoot?.querySelector("slot[name=footer]");return(t?.assignedElements({flatten:!0})??[]).flatMap(t=>[t,...t.querySelectorAll("button")].filter(t=>t instanceof HTMLButtonElement&&!t.disabled))}_wrap(t){const e=this.shadowRoot?.querySelector(".close"),i=this._footerButtons().at(-1);(t?e:i??e)?.focus()}_close(){this.busy||this.dispatchEvent(new CustomEvent(Kt,{bubbles:!0,composed:!0}))}render(){return I`
            <div class="backdrop" @click=${()=>this._close()}></div>
            <div class="trap start" tabindex="0" @focus=${()=>this._wrap(!1)}></div>
            <div class="panel" role="dialog" aria-modal="true" aria-label=${this.heading} tabindex="-1">
                <div class="grab"></div>
                <header>
                    <h2><slot name="heading">${this.heading}</slot></h2>
                    <button type="button" class="close" aria-label="Close" ?disabled=${this.busy} @click=${()=>this._close()}>&#x2715;</button>
                </header>
                <div class="body"><slot></slot></div>
                <footer><slot name="footer"></slot></footer>
            </div>
            <div class="trap end" tabindex="0" @focus=${()=>this._wrap(!0)}></div>
        `}}yt("comfort-optimizer-sheet",Qt);function Gt(t){return null==t||""===t||Array.isArray(t)&&0===t.length}function Xt(t){return null==t||""===t?null:"string"==typeof t&&/^\d\d:\d\d:\d\d$/.test(t)?t.slice(0,5):t}function Yt(t,e){return Array.isArray(t)||Array.isArray(e)?JSON.stringify(t??[])===JSON.stringify(e??[]):Xt(t)===Xt(e)}function te(t){return"object"==typeof t&&null!==t&&!Array.isArray(t)}function ee(t,e){if(te(t)&&te(e)){return[...new Set([...Object.keys(t),...Object.keys(e)])].every(i=>ee(t[i],e[i]))}return Array.isArray(t)&&Array.isArray(e)?t.length===e.length&&t.every((t,i)=>ee(t,e[i])):!(!Gt(t)||!Gt(e))||!Array.isArray(t)&&!Array.isArray(e)&&!te(t)&&!te(e)&&Yt(t,e)}class ie extends dt{constructor(){super(...arguments),this.picker=!1,this._values={},this._errors={},this._banner="",this._notice="",this._pending=!1,this._discard=!1,this._clean={},this._busy=!1}static{this.styles=[Rt,Tt,Ut]}static{this.properties={hass:{attribute:!1},entry:{attribute:!1},picker:{type:Boolean},section:{},_values:{state:!0},_errors:{state:!0},_banner:{state:!0},_notice:{state:!0},_pending:{state:!0},_discard:{state:!0}}}get unitLabel(){return String(this.entry?.unit??"").includes("C")?"C":"F"}firstUpdated(){"comfort"===this.section&&this.renderRoot.querySelector("#comfort")?.scrollIntoView?.({block:"start"})}set(t,e){this._values={...this._values,[t]:e}}close(){this.dispatchEvent(new CustomEvent(Kt,{bubbles:!0,composed:!0}))}formState(){return this._values}markClean(){this._clean=JSON.parse(JSON.stringify(this.formState()))}get dirty(){return!ee(this.formState(),this._clean)}requestClose(){this._pending||(this._discard?this._discard=!1:this.dirty?this._discard=!0:this.close())}frame(t,e,i){return I`<comfort-optimizer-sheet .heading=${t} ?busy=${this._pending}
            @sheet-close=${t=>{t.stopPropagation(),this.requestClose()}}>
            <span slot="heading">${t}</span>
            ${this.banners()}
            ${e}
            ${this._discard?I`<div slot="footer">
                      <div class="confirm discard" role="alert">Discard changes?</div>
                      <div class="btns"><span class="end">
                          ${this.button("Keep editing","ghost",()=>this._discard=!1)}
                          ${this.button("Discard","danger solid",()=>this.close())}
                      </span></div>
                  </div>`:i}
        </comfort-optimizer-sheet>`}async submit(t,e,i,s={}){const n=this.hass;if(this._busy||!n||!this.entry)return!1;this._busy=!0,this._pending=!0,this._errors={},this._banner="",this._notice="";try{await e()}catch(e){if(function(t){return"not_loaded"===It(t)}(e))this._notice="The home is reloading, try again in a moment.";else{const o=await Vt(n,e,t,s),r=Wt(e)??i(It(e));r?(this._errors={[r]:o},this.onFieldError(r),await this.updateComplete,this.fieldShown(r)||(this._errors={},this._banner=o)):this._banner=o}return!1}finally{this._busy=!1,this._pending=!1}return this.dispatchEvent(new CustomEvent("sheet-saved",{detail:{entry_id:this.entry.entry_id},bubbles:!0,composed:!0})),!0}onFieldError(t){}fieldShown(t){const e=this.shadowRoot;return null!==e&&null!==e.querySelector(`.ferr[data-for="${CSS.escape(t)}"], [data-field="${CSS.escape(t)}"] .ferr`)}banners(){return I`
            ${this._notice?I`<div class="banner info" role="status">${this._notice}</div>`:V}
            ${this._banner?I`<div class="banner" role="alert">${this._banner}</div>`:V}
        `}wrap(t,e,i,s={}){const n=this._errors[t];return I`<div class="field ${s.inline?"inline":""} ${n?"invalid":""}" data-field=${t}>
            <label for="f-${t}">${e}</label>
            ${i}
            ${s.desc?I`<div class="desc">${s.desc}</div>`:V}
            ${n?I`<div class="ferr" role="alert">${n}</div>`:V}
        </div>`}textField(t,e,i=""){return this.wrap(t,e,I`<input id="f-${t}" type="text" placeholder=${i}
            .value=${String(this._values[t]??"")}
            @input=${e=>this.set(t,e.target.value)} />`)}numberField(t,e,i={}){const s=this._values[t];return this.wrap(t,i.unit?`${e} (${i.unit})`:e,I`<input id="f-${t}" type="number" inputmode="decimal"
                step=${i.step??"any"} min=${i.min??V}
                .value=${null==s?"":String(s)}
                @input=${e=>{const i=e.target.value;this.set(t,""!==i&&Number.isFinite(Number(i))?Number(i):null)}} />`,{desc:i.desc})}timeField(t,e){return this.wrap(t,e,I`<input id="f-${t}" type="time"
            .value=${String(this._values[t]??"")}
            @input=${e=>this.set(t,e.target.value||null)} />`)}selectField(t,e,i,s){const n=String(this._values[t]??"");return this.wrap(t,e,I`<select id="f-${t}" @change=${e=>this.set(t,e.target.value)}>
                ${i.map(([t,e])=>I`<option value=${t} ?selected=${t===n}>${e}</option>`)}
            </select>`,{desc:s})}toggleField(t,e,i){const s=!0===this._values[t];return this.wrap(t,e,Pt({label:e,on:s,disabled:!1,onToggle:()=>this.set(t,!s)}),{desc:i,inline:!0})}entityField(t,e,i){return this.wrap(t,e,I`<comfort-optimizer-entity-input
                id="f-${t}"
                .hass=${this.hass}
                .value=${this._values[t]??(i.multiple?[]:"")}
                ?multiple=${!0===i.multiple}
                .domains=${i.domains}
                .deviceClasses=${i.deviceClasses}
                ?picker=${this.picker}
                .label=${e}
                @entity-change=${e=>this.set(t,e.detail.value)}
            ></comfort-optimizer-entity-input>`,{desc:i.desc})}comfortInput(t,e,i){return"time"===t.kind?I`<input type="time" aria-label=${t.label} .value=${String(e??"")}
                @input=${t=>i(t.target.value||null)} />`:I`<input type="number" inputmode="decimal" aria-label=${t.label}
            step=${"humidity"===t.kind?1:.1}
            .value=${null==e?"":String(e)}
            @input=${t=>{const e=t.target.value;i(""!==e&&Number.isFinite(Number(e))?Number(e):null)}} />`}comfortUnit(t){return"humidity"===t.kind?"%":"time"===t.kind?void 0:this.unitLabel}button(t,e,i,s){return I`<button type="button" class="btn ${e}" ?disabled=${this._pending}
            aria-busy=${this._pending&&s?"true":"false"}
            @click=${i}>${this._pending&&s?s:t}</button>`}}const se=["weather","price_sensor","outdoor_temp","outdoor_humidity","aqi_sensor","notify_script","flat_price","default_price","people","notify_services","hands_off","home_window_sensors","price_mode","notify_mode"],ne=["people","notify_services","hands_off","home_window_sensors"],oe=new Set(["send_message"]);yt("comfort-optimizer-home-sheet",class extends ie{constructor(){super(...arguments),this._ready=!1,this._fieldFor=t=>{switch(t){case"entity_not_found":{const t=this._values.weather;return"string"==typeof t&&this.hass?.states?.[t]?"price_sensor":"weather"}case"entity_unavailable":case"price_sensor_required":case"price_sensor_no_forecast":return"price_sensor";case"default_price_required":return"default_price";case"flat_price_required":return"flat_price";case"notify_script_required":return"notify_script";case"notify_services_required":return"notify_services";default:return}}}willUpdate(t){if(super.willUpdate(t),!this._ready&&this.entry){this._ready=!0;const t=this.entry.home,e={};for(const i of se)e[i]=ne.includes(i)?[...t[i]??[]]:t[i]??null;e.price_mode=e.price_mode??"sensor",e.notify_mode=e.notify_mode??"script";for(const i of Mt)e[i.key]=Nt(i,t[i.key]);this._values=e,this.markClean()}}async _save(){const t=this.hass,e=this.entry,i={};for(const t of se)if(!Yt(this._values[t],e.home[t])){const e=this._values[t];i[t]="string"==typeof e?e.trim():e??null}for(const{key:t}of Mt)Gt(this._values[t])||Yt(this._values[t],e.home[t])||(i[t]=this._values[t]);0!==Object.keys(i).length?await this.submit("home",()=>function(t,e,i){return t.callWS({type:`${mt}/update_home`,entry_id:e,values:i})}(t,e.entry_id,i),this._fieldFor):this.close()}_configPath(){return`/config/integrations/integration/${mt}#config_entry=${this.entry.entry_id}`}_openConfig(t){t.preventDefault(),history.pushState(null,"",this._configPath()),window.dispatchEvent(new CustomEvent("location-changed",{detail:{replace:!1}})),this.close()}_price(){const t=this._values.price_mode,e=this.entry.home.rate_periods,i=Array.isArray(e)?e.length:0;return I`
            <div class="sect">Price source</div>
            ${this.selectField("price_mode","Price source",[["sensor","Price sensor with a forecast"],["schedule","Rate schedule"],["flat","Flat price"]])}
            ${"sensor"===t?this.entityField("price_sensor","Price sensor",{domains:["sensor"],desc:"A sensor whose state is the price now and whose attributes hold a price forecast."}):V}
            ${"schedule"===t?I`${this.numberField("default_price","Default price",{min:0,desc:"The price per kWh outside every rate period."})}
                      <div class="muted rates">
                          Rate periods (${i} set): edit in the integration's Configure dialog.
                          <a href=${this._configPath()} @click=${t=>this._openConfig(t)}>Open the integration</a>
                      </div>`:V}
            ${"flat"===t?this.numberField("flat_price","Flat price",{min:0,desc:"The price per kWh at all times."}):V}
        `}_services(){const t=this._values.notify_services??[],e=Object.keys(this.hass?.services?.notify??{}).filter(t=>!oe.has(t)).map(t=>`notify.${t}`),i=[...new Set([...e,...t])].sort(),s=(e,i)=>this.set("notify_services",i?[...t,e]:t.filter(t=>t!==e));return this.wrap("notify_services","Notify services",I`<div class="checks">${0===i.length?I`<div class="muted">No notify services found.</div>`:i.map(e=>I`<label><input type="checkbox" value=${e}
                      .checked=${t.includes(e)}
                      @change=${t=>s(e,t.target.checked)} />${e}</label>`)}</div>`)}_comfortField(t){return"time"===t.kind?this.timeField(t.key,t.label):this.numberField(t.key,t.label,{unit:this.comfortUnit(t),step:"humidity"===t.kind?1:.1,min:"delta"===t.kind?0:void 0})}render(){if(!this.entry)return V;const t=`Edit ${this.entry.title}`,e=this._values.notify_mode;return this.frame(t,I`
            <div class="sect">Entities</div>
            ${this.entityField("weather","Weather",{domains:["weather"],desc:"A weather entity with an hourly forecast."})}
            ${this.entityField("outdoor_temp","Outdoor temperature sensor",{domains:["sensor"],deviceClasses:["temperature"],desc:"Optional."})}
            ${this.entityField("outdoor_humidity","Outdoor humidity sensor",{domains:["sensor"],deviceClasses:["humidity"],desc:"Optional."})}
            ${this.entityField("aqi_sensor","Air quality sensor",{domains:["sensor"],desc:"Optional. Windows are only suggested while the air is good."})}
            ${this.entityField("hands_off","Hands-off switches",{domains:["input_boolean","switch","binary_sensor"],multiple:!0,desc:"Optional. While any is on, nothing is written to any thermostat."})}
            ${this.entityField("home_window_sensors","Home window and door sensors",{domains:["binary_sensor"],deviceClasses:["door","window","opening"],multiple:!0,desc:"Optional. If any is open, the whole home counts as open."})}
            ${this._price()}
            <div class="sect">Notifications</div>
            ${this.entityField("people","People to notify",{domains:["person"],multiple:!0,desc:"Optional. Window notices go to the people who are home."})}
            ${this.selectField("notify_mode","Notify method",[["script","Script"],["services","Notify services"]],"Needed only if people are set.")}
            ${"services"===e?this._services():this.entityField("notify_script","Notify script",{domains:["script"],desc:"A script that takes the fields people, presence_filter, title, message and actions."})}
            <div class="sect" id="comfort">Comfort defaults</div>
            <div class="muted">Zones use these unless they override them.</div>
            ${Mt.map(t=>this._comfortField(t))}`,I`<div class="btns" slot="footer">
                ${this.button("Cancel","ghost",()=>this.requestClose())}
                <span class="end">${this.button("Save","primary",()=>{this._save()},"Saving")}</span>
            </div>`)}});const re={domains:["sensor"],deviceClasses:["temperature"]},ae={domains:["sensor"],deviceClasses:["humidity"]},de={domains:["sensor"],deviceClasses:["power","energy"]},le={domains:["binary_sensor"],deviceClasses:["door","window","opening"]},ce={domains:["binary_sensor"],deviceClasses:["occupancy","presence","motion"]},he=["write_min_change","write_min_interval_min","manual_pause_h","unocc_delay_min","recovery_min","stale_min"],pe=["temp_sensors","humidity_sensors","window_sensors","occupancy_sensors"],ue={name_required:"name",name_taken:"name",entity_not_found:"climate",entity_unavailable:"climate",climate_no_heat_cool:"climate",rated_kw_required:"rated_kw",dehum_rated_w_required:"dehum_rated_w",min_gap_invalid:"min_gap"};function me(t){const e={};for(const i of Ft)Gt(t[i.key])||(e[i.key]=Nt(i,t[i.key]));return e}class _e extends ie{constructor(){super(...arguments),this.zoneId=null,this._overrides={},this._step=1,this._confirm=!1,this._ready=!1,this._fieldFor=t=>ue[t]}static{this.properties={...ie.properties,zoneId:{attribute:!1},_overrides:{state:!0},_step:{state:!0},_confirm:{state:!0}}}get _zone(){return this.entry?.zones.find(t=>t.zone_id===this.zoneId)}get _adding(){return null===this.zoneId}_stored(){return this._zone?.data??{}}willUpdate(t){if(super.willUpdate(t),!this._ready&&this.entry){this._ready=!0;const t=this._stored(),e={...this.entry.zone_defaults??{}};for(const i of this.entry.zone_keys)void 0!==t[i]&&(e[i]=t[i]);for(const t of pe)e[t]=Array.isArray(e[t])?[...e[t]]:[];this._values=e,this._overrides=me(t.overrides??{}),this.markClean()}}_minGapLimit(){return String(Number((this.entry?.min_gap_limit??10).toPrecision(6)))}onFieldError(t){this._adding&&(this._step=Ft.some(e=>e.key===t)?2:1)}_placeholders(){return{min_gap_max:`${this._minGapLimit()} ${this.unitLabel}`}}formState(){return{values:this._values,overrides:this._overrides}}_comfortChanges(){const t=me(this._stored().overrides??{}),e={};for(const{key:i}of Ft){const s=this._overrides[i];Yt(s,t[i])||(e[i]=Gt(s)?null:s)}return e}async _save(){const t=this.hass,e=this.entry.entry_id;if(this._adding){const i={};for(const t of this.entry.zone_keys){const e=this._values[t];!pe.includes(t)&&"name"!==t&&Gt(e)||(i[t]="string"==typeof e?e.trim():e??[])}for(const[t,e]of Object.entries(this._overrides))Gt(e)||(i[t]=e);return void await this.submit("zone",()=>function(t,e,i){return t.callWS({type:`${mt}/add_zone`,entry_id:e,data:i})}(t,e,i),this._fieldFor,this._placeholders())}const i=this._stored(),s={};for(const t of this.entry.zone_keys)if(!Yt(this._values[t],i[t])){const e=this._values[t];s[t]="string"==typeof e?e.trim():e??null}Object.assign(s,this._comfortChanges()),0!==Object.keys(s).length?await this.submit("zone",()=>function(t,e,i,s){return t.callWS({type:`${mt}/update_zone`,entry_id:e,zone_id:i,data:s})}(t,e,this.zoneId,s),this._fieldFor,this._placeholders()):this.close()}async _remove(){const t=this.hass;await this.submit("zone",()=>function(t,e,i){return t.callWS({type:`${mt}/remove_zone`,entry_id:e,zone_id:i})}(t,this.entry.entry_id,this.zoneId),()=>{})}_homeValue(t){const e=this.entry?.home[t.key];return Gt(e)?this._zone?.effective[t.key]:e}_setOverride(t,e){const i={...this._overrides};void 0===e?delete i[t]:i[t]=e,this._overrides=i}_comfortRow(t){const e=t.key in this._overrides,i=this._homeValue(t),s=this.comfortUnit(t),n=this._errors[t.key];return I`<div class="ovr" data-comfort=${t.key}>
            <span>${t.label}${s?I` <span class="inh">(${s})</span>`:V}</span>
            ${e?I`<span class="val">
                      ${this.comfortInput(t,this._overrides[t.key],e=>this._setOverride(t.key,e))}
                      <button type="button" class="link warn" @click=${()=>this._setOverride(t.key,void 0)}>reset</button>
                  </span>`:I`<span class="val">
                      <span class="inh">${function(t,e){const i=Nt(t,e);return null===i||"number"==typeof i&&!Number.isFinite(i)?"--":"time"===t.kind?String(i):`${zt(Number(i),1)}${"humidity"===t.kind?"%":gt}`}(t,i)} from home</span>
                      <button type="button" class="link" @click=${()=>this._setOverride(t.key,Nt(t,i))}>override</button>
                  </span>`}
            ${n?I`<div class="ferr" role="alert" data-for=${t.key}>${n}</div>`:V}
        </div>`}_devices(){const t=this.unitLabel,e=this._values;return I`
            <div class="sect">Devices</div>
            ${this.textField("name","Name","e.g. Upstairs")}
            ${this.entityField("climate","Thermostat",{domains:["climate"],desc:"A climate entity that can heat, cool, or both."})}
            ${this.entityField("temp_sensors","Temperature sensors",{...re,multiple:!0,desc:"Optional. Without any, the thermostat's own reading is used."})}
            ${this.selectField("temp_combine","Combine temperatures by",[["mean","Average"],["min","Lowest"],["max","Highest"]])}
            ${this.entityField("humidity_sensors","Humidity sensors",{...ae,multiple:!0,desc:"Optional. Without any, the thermostat's humidity is used, if it has one."})}
            ${this.entityField("power_sensor","HVAC power or energy sensor",{...de,desc:"Optional. Without one, energy is estimated from run time and the rated power."})}
            ${Gt(e.power_sensor)?this.numberField("rated_kw","HVAC rated power",{unit:"kW",min:.01}):V}
            ${this.entityField("dehumidifier","Dehumidifier",{domains:["humidifier"],deviceClasses:["dehumidifier"],desc:"Optional."})}
            ${Gt(e.dehumidifier)?V:this.entityField("dehum_power_sensor","Dehumidifier power or energy sensor",de)}
            ${!Gt(e.dehumidifier)&&Gt(e.dehum_power_sensor)?this.numberField("dehum_rated_w","Dehumidifier rated power",{unit:"W",min:1}):V}
            ${this.entityField("fan_control","Fan speed control",{domains:["select","fan"],desc:"Optional. Used only to run the fan low while cooling to dehumidify."})}
            ${this.entityField("window_sensors","Zone window and door sensors",{...le,multiple:!0})}
            ${this.entityField("occupancy_sensors","Occupancy sensors",{...ce,multiple:!0})}
            ${this.toggleField("bedroom","Bedroom","Occupied through the sleep hours, whatever its sensors say.")}
            ${this.numberField("min_gap","Minimum low-high gap",{unit:t,step:.1,desc:`Must be less than ${this._minGapLimit()} ${t}.`})}
            <details ?open=${he.some(t=>void 0!==this._errors[t])}>
                <summary>Advanced</summary>
                ${this.numberField("write_min_change","Smallest setpoint change to write",{unit:t,min:0,step:.1})}
                ${this.numberField("write_min_interval_min","Minutes between writes",{min:0,step:1})}
                ${this.numberField("manual_pause_h","Hours to pause after a manual change",{min:0,step:.5})}
                ${this.numberField("unocc_delay_min","Minutes before a zone counts as unoccupied",{min:0,step:1})}
                ${this.numberField("recovery_min","Recovery target in minutes",{min:1,step:1})}
                ${this.numberField("stale_min","Minutes before a reading is stale",{min:1,step:1})}
            </details>
        `}_comfort(){return I`
            <div class="sect" id="comfort">Comfort</div>
            <div class="muted">Values without an override come from the home.</div>
            <div style="margin-top:6px;">${Ft.map(t=>this._comfortRow(t))}</div>
        `}_footer(){return this._adding?1===this._step?I`<div class="btns" slot="footer">
                      ${this.button("Cancel","ghost",()=>this.requestClose())}
                      <span class="end">${this.button("Next","primary",()=>this._step=2)}</span>
                  </div>`:I`<div class="btns" slot="footer">
                      ${this.button("Back","ghost",()=>this._step=1)}
                      <span class="end">${this.button("Add zone","primary",()=>{this._save()},"Adding")}</span>
                  </div>`:this._confirm?I`<div slot="footer">
                <div class="confirm" role="alert">Remove ${this._zone?.title}? Its entities are removed from Home Assistant.</div>
                <div class="btns">
                    <span class="end">
                        ${this.button("Keep","ghost",()=>this._confirm=!1)}
                        ${this.button("Remove","danger solid",()=>{this._remove()},"Removing")}
                    </span>
                </div>
            </div>`:I`<div class="btns" slot="footer">
            ${this.button("Remove zone","danger",()=>this._confirm=!0)}
            <span class="end">${this.button("Save","primary",()=>{this._save()},"Saving")}</span>
        </div>`}render(){if(!this.entry)return V;const t=this._adding?"New zone: "+(1===this._step?"devices":"comfort"):`Edit ${this._zone?.title??""}`;return this.frame(t,I`${this._adding?I`<div class="steps"><i class="on"></i><i class=${2===this._step?"on":""}></i></div>`:V}
            ${this._adding&&2===this._step?V:this._devices()}
            ${this._adding&&1===this._step?I`<div class="muted" style="margin-top:10px;">Step 2: comfort values, starting from the home's.</div>`:this._comfort()}`,this._footer())}}yt("comfort-optimizer-zone-sheet",_e);const fe="comfort-optimizer-sheet-host";class ve extends dt{constructor(){super(...arguments),this._picker=!1,this._message="",this._seq=0,this._onEdit=t=>{const e=t.detail;this._open(t,{entry_id:e.entry_id,zone_id:e.zone_id,section:e.section})},this._onAdd=t=>{this._open(t,{entry_id:t.detail.entry_id})}}static{this.properties={hass:{attribute:!1},_request:{state:!0},_entry:{state:!0},_picker:{state:!0},_message:{state:!0}}}connectedCallback(){super.connectedCallback(),window.addEventListener(ht,this._onEdit),window.addEventListener(pt,this._onAdd)}disconnectedCallback(){super.disconnectedCallback(),window.removeEventListener(ht,this._onEdit),window.removeEventListener(pt,this._onAdd)}async _open(t,e){const i=t.composedPath()[0],s=i?.hass??this.hass;if(!s||!0!==s.user?.is_admin||"string"!=typeof e.entry_id)return;this.hass=s;const n=++this._seq;this._request=e,this._entry=void 0,this._message="";try{const[{entries:t},i]=await Promise.all([_t(s,e.entry_id),vt()]);if(n!==this._seq)return;const o=t.find(t=>t.entry_id===e.entry_id);void 0!==o&&ct(o)?"string"!=typeof e.zone_id||o.zones.some(t=>t.zone_id===e.zone_id)?(this._picker=i,this._entry=o):this._message="This zone was not found":this._message="This home could not be loaded; check its settings"}catch{n===this._seq&&(this._message="This home could not be loaded right now; try again in a moment")}}_close(){this._seq++,this._request=void 0,this._entry=void 0,this._message=""}_saved(t){const e=t.detail.entry_id;this._close(),window.dispatchEvent(new CustomEvent(ut,{detail:{entry_id:e}}))}render(){const t=this._request;if(!t||!0!==this.hass?.user?.is_admin)return V;const e=this._entry;let i;return i=e?null===t.zone_id?I`<comfort-optimizer-home-sheet .hass=${this.hass} .entry=${e}
                .picker=${this._picker} .section=${t.section}></comfort-optimizer-home-sheet>`:I`<comfort-optimizer-zone-sheet .hass=${this.hass} .entry=${e}
                .zoneId=${t.zone_id??null} .picker=${this._picker}
                .section=${t.section}></comfort-optimizer-zone-sheet>`:I`<comfort-optimizer-sheet .heading=${"Comfort Optimizer"}>
                <div style="color: var(--secondary-text-color); padding: 8px 0;">${this._message||"Loading"}</div>
            </comfort-optimizer-sheet>`,I`<div @sheet-close=${()=>this._close()} @sheet-saved=${t=>this._saved(t)}>${i}</div>`}}let ye;function ge(){const t=document.querySelector(fe);return t?ye=t:(ye=document.createElement(fe),document.body.append(ye)),ye}function be(t){const e=I`
        <div class="k">
            ${t.label}${t.overridden?I`<span class="overridden" title="Overridden for this zone"></span>`:V}
        </div>
        <div class="v"><span>${t.value}</span>${t.stepper?function(t,e){const i=(i,s,n)=>I`
        <button
            type="button"
            aria-label="${n} ${t}"
            ?disabled=${e.pending}
            @click=${()=>e.onStep(i)}
        >${s}</button>
    `;return I`<span class="stepper ${e.pending?"pending":""}" aria-busy=${e.pending}>
        ${i(-1,"-","Decrease")}${i(1,"+","Increase")}
    </span>`}(t.label,t.stepper):V}</div>
    `;return t.onOpen?I`<button type="button" class="cell open" @click=${t.onOpen}>${e}</button>`:I`<div class="cell">${e}</div>`}function $e(t){return I`<div class="grid2">${t.map(be)}</div>`}yt(fe,ve);const xe=o`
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
    .stale { margin-top: 8px; }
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
`;class we extends dt{constructor(){super(...arguments),this._status="loading",this._pending=new Set,this._error="",this._stale=!1,this._menu=!1,this._seq=0,this._onRefresh=t=>{const e=t.detail?.entry_id;this._config&&this.hass&&(void 0===e||e===this._config.entry_id)&&(this._requested=this._config,this._load(this._config))}}static{this.styles=xe}static{this.properties={hass:{attribute:!1},_config:{state:!0},_entry:{state:!0},_status:{state:!0},_pending:{state:!0},_error:{state:!0},_stale:{state:!0},_menu:{state:!0}}}setConfig(t){if(!t||"string"!=typeof t.entry_id||""===t.entry_id)throw new Error("entry_id is required");this._config={...t},this._entry=void 0,this._status="loading"}getCardSize(){return 4}connectedCallback(){super.connectedCallback(),window.addEventListener(ut,this._onRefresh)}disconnectedCallback(){super.disconnectedCallback(),window.removeEventListener(ut,this._onRefresh),clearTimeout(this._retry),this._retry=void 0}get admin(){return!0===this.hass?.user?.is_admin}updated(t){var e;super.updated(t),t.has("hass")&&this.hass&&(e=this.hass,ye&&ye.isConnected&&ye.hass!==e&&(ye.hass=e))}notices(){return I`
            ${this._error?I`<div class="error" role="alert">${this._error}</div>`:V}
            ${this._stale?I`<div class="muted stale" role="status">Could not refresh; showing the last values</div>`:V}
        `}willUpdate(t){this.hass&&this._config&&"loading"===this._status&&this._requested!==this._config?(this._requested=this._config,this._load(this._config)):t.has("hass")&&"failed"===this._status&&!this._retry&&(this._retry=setTimeout(()=>{this._retry=void 0,this._requested=void 0,this._status="loading"},5e3))}async _load(t){const e=this.hass;if(!e)return;const i=++this._seq;try{const{entries:s}=await _t(e,t.entry_id);if(i!==this._seq)return;const n=s.find(e=>e.entry_id===t.entry_id);void 0!==n&&ct(n)?(this._entry=n,this._status="ready",this._stale=!1):this._status="invalid"}catch{if(i!==this._seq)return;void 0===this._entry?this._status="failed":this._stale=!0}}async call(t,e,i,s){const n=this.hass;if(this.admin&&n?.callService&&!this._pending.has(t)){this._pending=new Set(this._pending).add(t),this._error="";try{await n.callService(e,i,s)}catch(t){this._error=function(t){return"object"==typeof t&&null!==t&&"code"in t&&"not_loaded"===t.code}(t)?"The home is reloading, try again in a moment":function(t){const e="object"==typeof t&&null!==t&&"message"in t?String(t.message):"string"==typeof t?t:"";return""===e?"The change failed":e}(t)}finally{const e=new Set(this._pending);e.delete(t),this._pending=e}}}toggle(t,e,i){e&&this.call(t,"switch",i?"turn_off":"turn_on",{entity_id:e})}switchRow(t,e,i){if(!i)return V;const s="on"===xt(this.hass,i)?.state;return I`<div class="nrow"><span>${t}</span>${Pt({label:t,on:s,disabled:!this.admin||this._pending.has(e),onToggle:()=>this.toggle(e,i,s)})}</div>`}press(t){this._menu=!1,this.call(t,"button","press",{entity_id:t})}numberCell(t,e,i,s={}){const n=this.hass,o=xt(n,e),r=At(n,e),a={label:t,value:void 0===r?bt:i(r),overridden:!0===o?.attributes.overridden,...s};return this.admin&&e&&void 0!==o&&void 0!==r&&(a.stepper={pending:this._pending.has(e),onStep:t=>{const i=kt(o.attributes.step)??1,s=kt(o.attributes.min)??-1/0,n=kt(o.attributes.max)??1/0,a=function(t,e,i,s,n){if(!Number.isFinite(t)||!Number.isFinite(e)||e<=0)return null;const o=Number.isFinite(i)?i:-1/0,r=Number.isFinite(s)?s:1/0,a=Math.round(1e6*(t+n*e))/1e6;return Math.min(r,Math.max(o,a))}(r,i,s,n,t);null!==a&&this.call(e,"number","set_value",{entity_id:e,value:a})}}),a}comfortCells(t,e){const i=this.hass,s=t,n=t=>Ct(t);return[this.numberCell("Max",s.max_temp,n),this.numberCell("Awake min",s.min_temp_awake,n),this.numberCell("Asleep min",s.min_temp_asleep,n),this.numberCell("Humidity",s.humidity_goal,t=>`${zt(t,0)}%`),{label:"Sleep",value:`${Ot(i,s.sleep_start)}-${Ot(i,s.sleep_end)}`,onOpen:this.admin?e:void 0},{label:"Away",value:((t,e)=>`${void 0===t?bt:zt(t,0)}-${void 0===e?bt:zt(e,0)}${gt}`)(At(i,s.unocc_min_temp),At(i,s.unocc_max_temp)),onOpen:this.admin?e:void 0}]}emit(t,e){this.dispatchEvent(new CustomEvent(t,{detail:e,bubbles:!0,composed:!0}))}message(t){return I`<div class="card"><div class="message">${t}</div></div>`}render(){return this.hass&&"loading"!==this._status?"failed"===this._status?this.message("Comfort Optimizer is not reachable right now"):"invalid"!==this._status&&this._entry?this.renderCard(this._entry):this.message("This home could not be loaded; check its settings"):I`<div class="card"><div class="message">Loading</div></div>`}}const ke=W`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M3 17.25V21h3.75L17.8 9.94l-3.75-3.75L3 17.25zM20.7 7.04a1 1 0 0 0 0-1.41l-2.34-2.34a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z"/></svg>`,Ae=W`<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M12 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm0 2a2 2 0 1 0 0 4 2 2 0 0 0 0-4zm0 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/></svg>`,ze={sensor:"price sensor",schedule:"price schedule",flat:"flat rate"};function Ce(t,e,i){return null==t||!Number.isFinite(t)||null==e||!Number.isFinite(e)||null==i||!Number.isFinite(i)||i<=e?null:function(t,e,i){return Math.min(100,Math.max(0,(t-e)/(i-e)*100))}(t,e,i)}const Se=330;function Ee(t){return"number"==typeof t&&Number.isFinite(t)}function Oe(t){const e=function(t){const e=t.map(t=>t.price).filter(Ee).sort((t,e)=>t-e);if(0===e.length)return null;const i=Math.floor(e.length/2);return e.length%2==1?e[i]:(e[i-1]+e[i])/2}(t),i=[];return null===e||t.forEach((t,s)=>{if(Ee(t.price)&&t.price>e){const t=i[i.length-1];t&&t.end===s?t.end=s+1:i.push({start:s,end:s+1})}}),i}function Me(t){const e=Date.parse(t[0].t),i=t.length>1?Date.parse(t[1].t):NaN,s=Number.isFinite(e)&&Number.isFinite(i)?(i-e)/36e5:.25;return s>0?s*t.length:0}const Fe=[{tag:"comfort-optimizer-home-card",name:"Comfort Optimizer home",element:class extends we{_edit(t){this.emit(ht,{entry_id:this._config.entry_id,zone_id:null,...t?{section:t}:{}})}_delivery(t){const{notify_mode:e,notify_script:i,notify_services:s}=t.home;return"services"===e&&Array.isArray(s)&&s.length>0?` - via ${s.length} notify service${1===s.length?"":"s"}`:"string"==typeof i&&""!==i?` - via ${i}`:""}renderCard(t){const e=this.hass,i=t.home_entities,s=wt(e,i.enabled),n=t.zones.length,o=[void 0===s?bt:"on"===s?"Running":"Paused",ze[String(t.home.price_mode)]??"price",`${n} zone${1===n?"":"s"}`].join(" - "),r=wt(e,i.windows_open),a=(t,e,i=!1)=>I`<div><div class="muted">${t}</div><div class="n ${i?"good":""}">${e}</div></div>`,d=(t,i)=>I`<div class="cell"><div class="k">${t}</div><div class="v">${Ot(e,i)}</div></div>`;return I`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${t.title}</div>
                    ${i.enabled?Pt({label:"Enabled",on:"on"===s,disabled:!this.admin||this._pending.has("enabled"),onToggle:()=>this.toggle("enabled",i.enabled,"on"===s)}):V}
                    ${this.admin?I`<button type="button" class="ib" aria-label="Edit home"
                                @click=${()=>this._edit()}>${ke}</button>`:V}
                </div>
                <div class="muted" style="margin-top:4px;">${o}</div>
                <div class="stat">
                    ${a("Cost today",Et(e,i.cost_today))}
                    ${a("Est. saved",Et(e,i.saved_today),!0)}
                    ${a("Windows",void 0===r?bt:"on"===r?"Open":"Closed")}
                </div>
                <div class="sect">Notifications${this._delivery(t)}</div>
                <div style="margin-top:6px;">
                    ${this.switchRow("Window suggestions","window_suggestions",i.window_suggestions)}
                </div>
                <div class="grid2">${d("Quiet from",i.quiet_start)}${d("Quiet until",i.quiet_end)}</div>
                <div class="sect">Home comfort defaults</div>
                ${$e(this.comfortCells(i,()=>this._edit("comfort")))}
                ${this.notices()}
            </div>
        `}}},{tag:"comfort-optimizer-zone-card",name:"Comfort Optimizer zone",element:class extends we{constructor(){super(...arguments),this._onOutsideClick=t=>{this._menu&&!t.composedPath().includes(this)&&this._closeMenu(!1)},this._onKeydown=t=>{this._menu&&"Escape"===t.key&&this._closeMenu(!0)}}connectedCallback(){super.connectedCallback(),document.addEventListener("click",this._onOutsideClick),document.addEventListener("keydown",this._onKeydown)}disconnectedCallback(){super.disconnectedCallback(),document.removeEventListener("click",this._onOutsideClick),document.removeEventListener("keydown",this._onKeydown)}_trigger(){return this.shadowRoot?.querySelector('[aria-label="More actions"]')??null}_closeMenu(t){this._menu=!1,t&&this.updateComplete.then(()=>this._trigger()?.focus())}_items(){return[...this.shadowRoot?.querySelectorAll("[role=menuitem]")??[]]}_toggleMenu(){this._menu=!this._menu,this._menu&&this.updateComplete.then(()=>this._items()[0]?.focus())}_onMenuKey(t){if("ArrowDown"!==t.key&&"ArrowUp"!==t.key)return;t.preventDefault();const e=this._items(),i=e.indexOf(t.target),s="ArrowDown"===t.key?i+1:i-1;e[(s+e.length)%e.length]?.focus()}_onMenuFocusOut(t){const e=t.relatedTarget;null===e||this.shadowRoot?.querySelector(".menu")?.contains(e)||e===this._trigger()||(this._menu=!1)}_zone(t){return t.zones.find(t=>t.zone_id===this._config?.zone_id)}_edit(t,e){this.emit(ht,{entry_id:this._config.entry_id,zone_id:t,...e?{section:e}:{}})}renderCard(t){const e=this.hass,i=this._zone(t);if(!i)return this.message("This zone was not found");const s=i.entities,n=t.unit,o=function(t,e,i){const s=[];for(const n of Array.isArray(e)?e:[]){const e=xt(t,String(n)),o=kt(e?.state);void 0!==e&&void 0!==o&&s.push(St(o,e.attributes.unit_of_measurement,i))}return 0===s.length?void 0:s.reduce((t,e)=>t+e,0)/s.length}(e,i.data.temp_sensors,n),r=function(t,e){const i=[];for(const s of Array.isArray(e)?e:[]){const e=At(t,String(s));void 0!==e&&i.push(e)}return 0===i.length?void 0:i.reduce((t,e)=>t+e,0)/i.length}(e,i.data.humidity_sensors),a=function(t,e,i){if("string"!=typeof e)return;const s=xt(t,e),n=kt(s?.attributes.temperature);return void 0===s||void 0===n?void 0:St(n,s.attributes.temperature_unit,i)}(e,t.home.weather,n),d=At(e,s.target_low),l=At(e,s.target_high),c=At(e,s.unocc_min_temp)??(void 0===d?void 0:d-4),h=At(e,s.unocc_max_temp)??(void 0===l?void 0:l+4),p=wt(e,s.reason),u=(m=xt(e,s.status)?.attributes.plan,Array.isArray(m)?m.filter(t=>"object"==typeof t&&null!==t):[]);var m;const _=[{id:s.reset_overrides,text:"Reset to home values"},{id:s.relearn_baseline,text:"Re-learn baseline"}].filter(t=>t.id),f=(t,e,i=!1)=>I`<div><div class="muted">${t}</div><div class="n ${i?"good":""}">${e}</div></div>`,v=At(e,s.minutes_outside_today),y=this.comfortCells(s,()=>this._edit(i.zone_id,"comfort"));return I`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${i.title}</div>
                    ${function(t,e){return"on"===xt(t,e)?.state}(e,s.shadow_mode)?I`<span class="chip">Shadow</span>`:V}
                    ${this.admin?I`<button type="button" class="ib" aria-label="Edit zone"
                                @click=${()=>this._edit(i.zone_id)}>${ke}</button>`:V}
                    ${this.admin&&_.length>0?I`<button type="button" class="ib" aria-label="More actions"
                                aria-haspopup="menu" aria-expanded=${this._menu?"true":"false"}
                                @click=${()=>this._toggleMenu()}>${Ae}</button>`:V}
                </div>
                ${this._menu&&this.admin?I`<div class="menu" role="menu" @keydown=${t=>this._onMenuKey(t)} @focusout=${t=>this._onMenuFocusOut(t)}>
                          ${_.map(t=>I`<button type="button" role="menuitem"
                              ?disabled=${this._pending.has(t.id)}
                              @click=${()=>{this.press(t.id),this._closeMenu(!0)}}>${t.text}</button>`)}
                      </div>`:V}
                <div class="hrow" style="margin-top:12px; align-items:flex-end;">
                    <div class="big">${Ct(o)}</div>
                    <div class="muted" style="margin-bottom:4px;">
                        ${void 0===r?bt:`${Math.round(r)}%`} RH${void 0===a?V:` - outside ${zt(a,0)}${gt}`}
                    </div>
                </div>
                ${function({indoor:t,low:e,high:i,scaleMin:s,scaleMax:n}){const o=Ce(t,s,n),r=Ce(e,s,n),a=Ce(i,s,n),d=t=>void 0===t?"--":zt(t);return I`
        <div class="bar">
            ${null!==r&&null!==a?I`<div class="band" style="left:${r}%; right:${100-a}%"></div>`:V}
            ${null!==o?I`<div class="mark" style="left:${o}%"></div>`:V}
        </div>
        <div class="scale">
            <span>${d(s)}</span><span>${d(e)}</span>
            <span>${d(i)}</span><span>${d(n)}</span>
        </div>
    `}({indoor:o,low:d,high:l,scaleMin:c,scaleMax:h})}
                ${p?I`<div class="reason">${p}</div>`:V}
                <div class="sect">${function(t){const e=0===t.length?36:Math.round(Me(t));return`Next ${e>0?e:36} hours`}(u)}</div>
                ${function(t){if(0===t.length)return I`<div class="muted empty">No plan yet</div>`;const e=t.length,i=t=>1===e?6:6+t/(e-1)*318,s=1===e?Se:318/(e-1),n=t.flatMap(t=>[t.low,t.high,t.t_pred]).filter(Ee),o=n.length?Math.min(...n):0,r=(n.length?Math.max(...n):1)-o||1,a=t=>56-(t-o)/r*52,d=t=>Math.round(10*t)/10,l=Oe(t).map(({start:t,end:e})=>W`<rect class="shade" x=${d(Math.max(0,i(t)-s/2))}
            y="0" width=${d(Math.min(Se,i(e-1)+s/2)-Math.max(0,i(t)-s/2))}
            height=${60}></rect>`),c=[];let h=[];const p=()=>{if(h.length>0){const e=h.map(e=>`${d(i(e))} ${d(a(t[e].high))}`),s=[...h].reverse().map(e=>`${d(i(e))} ${d(a(t[e].low))}`);c.push(W`<path class="tband" d=${`M${e.join(" L")} L${s.join(" L")} Z`}></path>`)}h=[]};t.forEach((t,e)=>{Ee(t.low)&&Ee(t.high)?h.push(e):p()}),p();let u="",m=!1;t.forEach((t,e)=>{Ee(t.t_pred)?(u+=`${m?"L":"M"}${d(i(e))} ${d(a(t.t_pred))} `,m=!0):m=!1});const _=t[0],f=Me(t),v=t=>`${Math.round(f*t)}h`;return I`
        <svg class="spark" viewBox="0 0 ${Se} ${60}" width="100%" role="img" aria-label="Planned indoor temperature">
            ${l}${c}
            ${u?W`<path class="line" d=${u.trim()}></path>`:""}
            ${Ee(_.t_pred)?W`<circle class="now" cx=${d(i(0))} cy=${d(a(_.t_pred))} r="3"></circle>`:""}
        </svg>
        <div class="scale">
            <span>now</span><span>${v(1/3)}</span><span>${v(2/3)}</span><span>${v(1)}</span>
        </div>
    `}(u)}
                <div class="sect">Comfort settings</div>
                ${$e(y)}
                <div style="margin-top:6px;">
                    ${this.switchRow("Comfort alerts","comfort_alerts",s.comfort_alerts)}
                </div>
                ${this.notices()}
                <div class="stat">
                    ${f("Cost today",Et(e,s.cost_today))}
                    ${f("Est. saved",Et(e,s.saved_today),!0)}
                    ${f("Minutes outside",void 0===v?bt:zt(v,0))}
                </div>
            </div>
        `}}},{tag:"comfort-optimizer-add-zone-card",name:"Comfort Optimizer add zone",element:class extends we{getCardSize(){return 1}renderCard(t){return this.admin?I`<button type="button" class="add" @click=${()=>this.emit(pt,{entry_id:this._config.entry_id})}
        >+ Add zone</button>`:I``}}}];function Ne(t){return{type:"grid",cards:[t]}}class Pe extends HTMLElement{static async generate(t,e){const{entries:i}=await _t(e),s=!0===e.user?.is_admin,n=[];for(const t of i.filter(ct)){n.push(Ne({type:"custom:comfort-optimizer-home-card",entry_id:t.entry_id}));for(const e of t.zones)n.push(Ne({type:"custom:comfort-optimizer-zone-card",entry_id:t.entry_id,zone_id:e.zone_id}));s&&n.push(Ne({type:"custom:comfort-optimizer-add-zone-card",entry_id:t.entry_id}))}return 0===n.length&&n.push(Ne({type:"markdown",content:"# Comfort Optimizer is not set up\n\nAdd the Comfort Optimizer integration under Settings, Devices & services, then reload this dashboard."})),{title:"Comfort Optimizer",views:[{type:"sections",title:"Comfort Optimizer",path:"comfort-optimizer",max_columns:2,sections:n}]}}}const Re="ll-strategy-dashboard-comfort-optimizer",Te="comfort-optimizer";customElements.get(Re)||customElements.define(Re,Pe),window.customCards=window.customCards||[];for(const{tag:t,name:e,element:i}of Fe)customElements.get(t)||customElements.define(t,i),window.customCards.some(e=>e.type===t)||window.customCards.push({type:t,name:e});window.customStrategies=window.customStrategies||[],window.customStrategies.some(t=>t.type===Te)||window.customStrategies.push({description:"Controls and zones of your Comfort Optimizer homes.",documentationURL:"https://github.com/zybron/ha-comfort-optimizer",name:"Comfort Optimizer",strategyType:"dashboard",type:Te}),document.body?ge():document.addEventListener("DOMContentLoaded",()=>ge(),{once:!0});
